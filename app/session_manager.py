"""Session management with Redis integration and thread safety.

This module provides a thread-safe session manager that handles user sessions
and conversation state with automatic failover between Redis and in-memory storage.

Key Features:
1. Thread Safety: Uses RLock per session to prevent race conditions
2. Redis Integration: Primary storage with automatic failover
3. Session Expiration: Automatic cleanup of expired sessions
5. Lazy Initialization: Defers Redis connection until first use

Architecture:
- Each session has its own RLock for fine-grained locking
- Manager lock protects the session lock dictionary
- Background thread handles cleanup for in-memory sessions
- Redis handles its own expiration via TTL

Session Structure:
    {
        'id': str,
        'created_at': ISO timestamp,
        'last_activity': ISO timestamp,
        'processing_state': str,
        'ready_for_input': bool,
        'conversation_history': List[Dict],
        'metadata': Dict
    }

Thread Safety:
    The manager uses a two-level locking strategy:
    1. Manager lock: Protects session lock creation/deletion
    2. Session locks: Protect individual session data
    
    This prevents deadlocks and ensures consistency during concurrent access.

Redis Failover:
    If Redis is unavailable or fails, the manager automatically falls back
    to in-memory storage, ensuring the application remains functional.
"""

import logging
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from flask import current_app

logger = logging.getLogger(__name__)

class SessionManager:
    """Thread-safe session manager with Redis support and automatic failover.
    
    This class manages user sessions for the voice assistant, providing:
    - Thread-safe access to session data
    - Persistent storage via Redis (when available)
    - Automatic failover to in-memory storage
    - Session expiration and cleanup
        
    The manager uses lazy initialization to defer Redis connection setup
    until the Flask application context is available.
    
    Attributes:
        sessions: In-memory session storage (fallback)
        session_locks: Per-session RLocks for thread safety
        manager_lock: RLock for managing the locks dictionary
        redis_client: Redis connection (when available)
        _cleanup_thread: Background thread for session cleanup
        _cleanup_stop_event: Event to signal cleanup thread shutdown
        _initialized: Flag to track initialization state
    """
    
    def __init__(self) -> None:
        """Initialize session manager with thread-safe data structures.
        
        The manager starts uninitialized and performs lazy initialization
        on first use to ensure Flask app context is available.
        """
        self.sessions: Dict[str, Dict[str, Any]] = {}
        self.session_locks: Dict[str, threading.RLock] = {}
        self.manager_lock: threading.RLock = threading.RLock()  # For managing the locks dictionary
        self.redis_client: Optional[Any] = None  # Redis client when available
        self._cleanup_thread: Optional[threading.Thread] = None
        self._cleanup_stop_event: threading.Event = threading.Event()
        self._initialized: bool = False
    
    def _ensure_initialized(self) -> None:
        """Ensure the session manager is fully initialized.
        
        This method performs lazy initialization on first use, which:
        1. Initializes Redis connection if available
        2. Starts the cleanup background thread
        
        Lazy initialization ensures the Flask app context is available
        when accessing configuration values.
        """
        if not self._initialized:
            self._init_redis()
            self._start_cleanup_thread()
            self._initialized = True
    
    def _init_redis(self) -> None:
        """Initialize Redis client if enabled in configuration.
        
        Attempts to create a Redis connection based on Flask configuration.
        Falls back gracefully to in-memory storage if:
        - Redis is disabled in config
        - No Flask app context is available
        - Redis connection fails
        
        This ensures the application remains functional even without Redis.
        """
        try:
            # Only initialize if we have a Flask app context
            if current_app and current_app.config.get('REDIS_ENABLED'):
                import redis
                self.redis_client = redis.from_url(
                    current_app.config['REDIS_URL'],
                    decode_responses=True  # Automatically decode responses to strings
                )
                logger.info("Redis client initialized for session management")
        except RuntimeError:
            # No application context available - this is expected during testing
            logger.info("No Flask app context available, Redis initialization deferred")
            self.redis_client = None
        except Exception as e:
            # Redis connection failed - fall back to in-memory storage
            logger.warning(f"Redis initialization failed, using in-memory storage: {str(e)}")
            self.redis_client = None
    
    def _get_session_lock(self, session_id: str) -> threading.RLock:
        """Get or create a lock for a session.
        
        This method ensures each session has its own RLock for thread-safe
        access. The manager lock protects the creation of new session locks
        to prevent race conditions.
        
        Args:
            session_id: Unique session identifier
            
        Returns:
            threading.RLock: The lock for the specified session
        """
        with self.manager_lock:
            if session_id not in self.session_locks:
                self.session_locks[session_id] = threading.RLock()
            return self.session_locks[session_id]
    
    def create_session(self, session_id: str, jwt_token: str, auth_data: Optional[Dict[str, Any]] = None, user_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Create a new session with initial state and authentication data.
        
        Creates a session with default values and stores it in Redis
        (if available) or in-memory storage. The session includes
        processing state, metadata, and authenticated user information.
        
        Args:
            session_id: Unique identifier for the session
            jwt_token: JWT token for authentication sent from the client
            auth_data: Authentication data from token validation (optional)
            user_info: Extracted user information from auth_data (optional)
            
        Returns:
            Dict[str, Any]: The newly created session object
            
        Note:
            Thread-safe: Uses session-specific lock
        """
        self._ensure_initialized()
        lock = self._get_session_lock(session_id)
        
        with lock:
            # Extract integrated data for easy access
            integrated_data = auth_data.get('integrated_data') if auth_data else None
            
            session = {
                'id': session_id,
                'jwt_token': jwt_token,
                'auth_data': auth_data or {},
                'user_info': user_info or {},
                'integrated_data': integrated_data,  # Store decompressed data separately for easy access
                'created_at': datetime.now(timezone.utc).isoformat(),
                'last_activity': datetime.now(timezone.utc).isoformat(),
                'processing_state': 'pending',
                'ready_for_input': True,
                'conversation_history': [],
                'metadata': {
                    'message_count': 0,
                    'total_duration': 0,
                    'user_id': user_info.get('user_id') if user_info else None,
                    'user_name': user_info.get('user_name') if user_info else None,
                    'authenticated': bool(auth_data),
                    'has_integrated_data': bool(integrated_data),
                    'integrated_data_size': len(integrated_data) if isinstance(integrated_data, (dict, list)) else 0
                }
            }
            
            # Store session
            if self.redis_client:
                try:
                    session_key = f"session:{session_id}"
                    # Try to get timeout from Flask config, fallback to default
                    try:
                        timeout = current_app.config.get('SESSION_TIMEOUT', 3600)
                    except RuntimeError:
                        timeout = 3600
                    
                    self.redis_client.setex(
                        session_key,
                        timeout,
                        json.dumps(session)
                    )
                except Exception as e:
                    logger.error(f"Redis storage failed: {str(e)}")
                    self.sessions[session_id] = session
            else:
                self.sessions[session_id] = session
            
            logger.info(f"Created session: {session_id}")
            return session
    
    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve session by ID from storage.
        
        Attempts to get the session from Redis first, falling back to
        in-memory storage if Redis is unavailable. Updates the last
        activity timestamp on access.
        
        Args:
            session_id: Session identifier to retrieve
            
        Returns:
            Optional[Dict[str, Any]]: Session data if found, None otherwise
            
        Note:
            Thread-safe: Uses session-specific lock
        """
        self._ensure_initialized()
        lock = self._get_session_lock(session_id)
        
        with lock:
            if self.redis_client:
                try:
                    session_key = f"session:{session_id}"
                    session_data = self.redis_client.get(session_key)
                    if session_data:
                        session = json.loads(session_data)
                        # Update last activity
                        session['last_activity'] = datetime.now(timezone.utc).isoformat()
                        self._update_session(session_id, session)
                        return session
                except Exception as e:
                    logger.error(f"Redis retrieval failed: {str(e)}")
            
            # Fallback to in-memory
            session = self.sessions.get(session_id)
            if session:
                session['last_activity'] = datetime.now(timezone.utc).isoformat()
            return session
    
    def update_session(self, session_id: str, updates: Dict[str, Any]) -> bool:
        """Update session data with new values.
        
        Updates specific fields in the session and refreshes the last_activity timestamp.
        
        Args:
            session_id: Session to update
            updates: Dictionary of fields to update
            
        Returns:
            bool: True if update successful, False if session not found
            
        Note:
            Thread-safe: Uses session-specific lock
        """
        self._ensure_initialized()
        lock = self._get_session_lock(session_id)
        
        with lock:
            session = self.get_session(session_id)
            if not session:
                return False
            
            # Update session data
            for key, value in updates.items():
                session[key] = value
            
            session['last_activity'] = datetime.now(timezone.utc).isoformat()
            
            return self._update_session(session_id, session)
    
    def _update_session(self, session_id: str, session: Dict[str, Any]) -> bool:
        """Internal method to persist session to storage.
        
        Writes the session data to Redis with TTL or to in-memory storage.
        This method assumes the caller holds the appropriate session lock.
        
        Args:
            session_id: Session identifier
            session: Complete session data to store
            
        Returns:
            bool: Always True (for consistency)
            
        Note:
            Not thread-safe: Caller must hold session lock
        """
        if self.redis_client:
            try:
                session_key = f"session:{session_id}"
                # Try to get timeout from Flask config, fallback to default
                try:
                    timeout = current_app.config.get('SESSION_TIMEOUT', 3600)
                except RuntimeError:
                    timeout = 3600
                
                self.redis_client.setex(
                    session_key,
                    timeout,
                    json.dumps(session)
                )
                return True
            except Exception as e:
                logger.error(f"Redis update failed: {str(e)}")
        
        # Fallback to in-memory
        self.sessions[session_id] = session
        return True
    
    
    def remove_session(self, session_id: str) -> bool:
        """Remove a session from all storage.
        
        Deletes the session from Redis (if available) and in-memory storage.
        Also cleans up the associated session lock to prevent memory leaks.
        
        Args:
            session_id: Session to remove
            
        Returns:
            bool: Always True (for consistency)
            
        Note:
            Thread-safe: Uses both session and manager locks
        """
        self._ensure_initialized()
        lock = self._get_session_lock(session_id)
        
        with lock:
            if self.redis_client:
                try:
                    session_key = f"session:{session_id}"
                    self.redis_client.delete(session_key)
                    logger.info(f"Removed session from Redis: {session_id}")
                except Exception as e:
                    logger.error(f"Redis deletion failed: {str(e)}")
            
            # Remove from in-memory storage
            if session_id in self.sessions:
                del self.sessions[session_id]
                logger.info(f"Removed session from memory: {session_id}")
            
            # Clean up the lock
            with self.manager_lock:
                if session_id in self.session_locks:
                    del self.session_locks[session_id]
            
            return True
    
    def cleanup_expired_sessions(self) -> None:
        """Clean up expired sessions from in-memory storage.
        
        This method is only used for in-memory storage as Redis handles
        expiration automatically via TTL. Sessions are considered expired
        if their last activity exceeds the configured SESSION_TIMEOUT.
        
        Note:
            Called periodically by the cleanup background thread
        """
        if self.redis_client:
            # Redis handles expiration automatically via TTL
            return
        
        current_time = datetime.now(timezone.utc)
        
        # Try to get timeout from Flask config, fallback to default
        try:
            timeout = timedelta(seconds=current_app.config.get('SESSION_TIMEOUT', 3600))
        except RuntimeError:
            # No Flask app context available, use default
            timeout = timedelta(seconds=3600)
        
        expired_sessions = []
        
        for session_id, session in self.sessions.items():
            last_activity = datetime.fromisoformat(session['last_activity'])
            if current_time - last_activity > timeout:
                expired_sessions.append(session_id)
        
        for session_id in expired_sessions:
            self.remove_session(session_id)
        
        if expired_sessions:
            logger.info(f"Cleaned up {len(expired_sessions)} expired sessions")
    
    def _start_cleanup_thread(self) -> None:
        """Start the background cleanup thread for session expiration.
        
        Creates a daemon thread that periodically removes expired sessions
        from in-memory storage. The thread only runs when Redis is not
        available, as Redis handles its own expiration.
        
        The thread is daemon to ensure it doesn't prevent shutdown.
        """
        if self._cleanup_thread is None or not self._cleanup_thread.is_alive():
            self._cleanup_stop_event.clear()
            self._cleanup_thread = threading.Thread(
                target=self._cleanup_worker, 
                daemon=True,
                name="SessionCleanup"
            )
            self._cleanup_thread.start()
            logger.info("Started session cleanup background thread")
    
    def _cleanup_worker(self) -> None:
        """Background worker that periodically cleans expired sessions.
        
        Runs every 5 minutes to remove expired sessions from in-memory
        storage. Uses the stop event for graceful shutdown.
        
        Only performs cleanup when Redis is not available, as Redis
        handles its own expiration via TTL.
        """
        cleanup_interval = 300  # 5 minutes
        
        while not self._cleanup_stop_event.is_set():
            try:
                # Only cleanup in-memory sessions, Redis handles its own expiration
                if not self.redis_client:
                    self.cleanup_expired_sessions()
                
                # Wait for cleanup interval or stop event
                if self._cleanup_stop_event.wait(timeout=cleanup_interval):
                    break
                    
            except Exception as e:
                logger.error(f"Error in session cleanup worker: {str(e)}")
                # Wait a bit before retrying
                if self._cleanup_stop_event.wait(timeout=30):
                    break
        
        logger.info("Session cleanup worker stopped")
    
    def shutdown(self) -> None:
        """Gracefully shutdown the session manager.
        
        Performs cleanup tasks:
        1. Stops the cleanup background thread
        2. Closes Redis connection if active
        
        This method should be called during application shutdown
        to ensure proper resource cleanup.
        """
        logger.info("Shutting down session manager")
        
        # Stop the cleanup thread
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            self._cleanup_stop_event.set()
            self._cleanup_thread.join(timeout=5)
            if self._cleanup_thread.is_alive():
                logger.warning("Cleanup thread did not stop gracefully")
        
        # Close Redis connection if exists
        if self.redis_client:
            try:
                self.redis_client.close()
                logger.info("Redis connection closed")
            except Exception as e:
                logger.error(f"Error closing Redis connection: {str(e)}")
    
    def get_active_sessions_count(self) -> int:
        """Get count of currently active sessions.
        
        Queries Redis for session keys or counts in-memory sessions.
        Useful for monitoring and metrics.
        
        Returns:
            int: Number of active sessions
            
        Note:
            This may be slow with many Redis sessions due to KEYS command
        """
        if self.redis_client:
            try:
                # Note: KEYS command can be slow with many keys
                # Consider using SCAN in production with many sessions
                keys = self.redis_client.keys("session:*")
                return len(keys)
            except Exception as e:
                logger.error(f"Redis key count failed: {str(e)}")
        
        return len(self.sessions)
    
    def get_session_stats(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get statistics for a specific session.
        
        Retrieves session metrics including duration, message count,
        and activity timestamps. Useful for analytics and monitoring.
        
        Args:
            session_id: Session to get stats for
            
        Returns:
            Optional[Dict[str, Any]]: Session statistics if found, None otherwise
            
        Note:
            Thread-safe: Uses get_session which handles locking
        """
        session = self.get_session(session_id)
        if not session:
            return None
        
        created_at = datetime.fromisoformat(session['created_at'])
        last_activity = datetime.fromisoformat(session['last_activity'])
        
        return {
            'session_id': session_id,
            'duration': (last_activity - created_at).total_seconds(),
            'message_count': session['metadata']['message_count'],
            'conversation_turns': len(session.get('conversation_history', [])),
            'created_at': session['created_at'],
            'last_activity': session['last_activity']
        }
    
    def add_conversation_turn(self, session_id: str, user_message: str, assistant_response: str) -> bool:
        """Add a conversation turn to session history.
        
        Adds both user message and assistant response as a complete conversation turn.
        Maintains conversation history for multi-turn context.
        
        Args:
            session_id: Session to update
            user_message: User's input (transcribed speech or text)
            assistant_response: Assistant's response text
            
        Returns:
            bool: True if successful, False if session not found
            
        Note:
            Thread-safe: Uses session-specific lock
        """
        self._ensure_initialized()
        lock = self._get_session_lock(session_id)
        
        with lock:
            session = self.get_session(session_id)
            if not session:
                return False
            
            # Add conversation turn
            conversation_turn = {
                'user': user_message,
                'assistant': assistant_response,
                'timestamp': datetime.now(timezone.utc).isoformat()
            }
            
            if 'conversation_history' not in session:
                session['conversation_history'] = []
            
            session['conversation_history'].append(conversation_turn)
            
            # Limit history to last 50 turns to prevent unbounded growth
            if len(session['conversation_history']) > 50:
                session['conversation_history'] = session['conversation_history'][-50:]
            
            # Update message count
            session['metadata']['message_count'] = len(session['conversation_history'])
            
            return self._update_session(session_id, session)
    
    def get_conversation_history(self, session_id: str) -> Optional[List[Dict[str, Any]]]:
        """Get conversation history for a session.
        
        Retrieves the complete conversation history containing user messages
        and assistant responses with timestamps.
        
        Args:
            session_id: Session to get history for
            
        Returns:
            Optional[List[Dict]]: Conversation history if found, None if session doesn't exist
            
        Note:
            Thread-safe: Uses get_session which handles locking
        """
        session = self.get_session(session_id)
        if not session:
            return None
        
        return session.get('conversation_history', [])
    
    def clear_conversation_history(self, session_id: str) -> bool:
        """Clear conversation history for a session.
        
        Removes all conversation turns while preserving other session data.
        Resets message count to 0.
        
        Args:
            session_id: Session to clear history for
            
        Returns:
            bool: True if successful, False if session not found
            
        Note:
            Thread-safe: Uses session-specific lock
        """
        self._ensure_initialized()
        lock = self._get_session_lock(session_id)
        
        with lock:
            session = self.get_session(session_id)
            if not session:
                return False
            
            # Clear conversation history
            session['conversation_history'] = []
            session['metadata']['message_count'] = 0
            
            return self._update_session(session_id, session)
    
    def get_integrated_data(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Get decompressed integrated data for a session.
        
        Retrieves the decompressed integrated data that was obtained during
        authentication. This data contains user-specific information from
        the authentication service.
        
        Args:
            session_id: Session to get integrated data for
            
        Returns:
            Optional[Dict]: Decompressed integrated data if available, None otherwise
            
        Note:
            Thread-safe: Uses get_session which handles locking
        """
        session = self.get_session(session_id)
        if not session:
            return None
        
        return session.get('integrated_data')
    
    def has_integrated_data(self, session_id: str) -> bool:
        """Check if a session has integrated data available.
        
        Args:
            session_id: Session to check
            
        Returns:
            bool: True if integrated data is available, False otherwise
        """
        integrated_data = self.get_integrated_data(session_id)
        return integrated_data is not None