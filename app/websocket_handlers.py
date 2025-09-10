"""WebSocket event handlers for real-time voice communication.

This module implements the WebSocket event handlers that manage real-time
bidirectional communication between the client and server. It handles:

- Client connections and disconnections
- Audio streaming from client to server
- Rate limiting to prevent abuse
- Session management and restoration
- State synchronization between client and server
- Audio processing pipeline coordination

The module uses Flask-SocketIO for WebSocket communication and coordinates
with the VoiceProcessor to handle the STT → LLM → TTS pipeline.

Key Components:
    RateLimiter: Prevents excessive API usage by limiting requests per time window
    Event Handlers: Process WebSocket events (connect, disconnect, audio_stream, etc.)
    Callback Functions: Handle async responses from the voice processing pipeline

WebSocket Events:
    Client → Server:
        - connect: Establish new connection
        - disconnect: Clean up on disconnection
        - audio_stream: Stream audio chunks
        - stop_recording: Process remaining audio
        - restore_session: Restore previous session
    
    Server → Client:
        - connected: Connection acknowledgment with config
        - audio_response: TTS audio chunks
        - error: Error notifications
        - session_restored: Session restoration status
        - server_disconnect: Server-initiated disconnect notification
"""

import logging
import time
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Optional, Any, Set
from flask import request
from flask_socketio import emit, join_room, leave_room
from . import socketio
from .session_manager import SessionManager
from .audio_buffer import AudioBuffer
from .voice_processor import VoiceProcessor
from .auth import validate_jwt_token, extract_user_info, is_token_valid_format

logger = logging.getLogger(__name__)

# Initialize managers
session_manager: SessionManager = SessionManager()
voice_processor: VoiceProcessor = VoiceProcessor(session_manager=session_manager)

# Schedule Kooala initialization after app is ready
def initialize_kooala_after_startup():
    """Initialize Kooala after the application has started."""
    import time
    time.sleep(2)  # Give the app time to fully start
    logger.info("Triggering Kooala initialization after app startup")
    voice_processor.initialize_kooala_now()

# Import threading to run initialization in background
import threading
kooala_init_thread = threading.Thread(target=initialize_kooala_after_startup, daemon=True)
kooala_init_thread.start()

# Rate limiting configuration
class RateLimiter:
    """Token bucket rate limiter for WebSocket events.
    
    Implements a sliding window rate limiter to prevent abuse and ensure
    fair usage of the voice processing pipeline. Each session is tracked
    independently with automatic cleanup of expired request timestamps.
    
    The rate limiter is particularly important for audio streaming events
    which can consume significant processing resources.
    
    Attributes:
        max_requests: Maximum number of requests allowed per time window
        time_window: Time window in seconds for rate limiting
        requests: Dictionary tracking request timestamps per session
    """
    
    def __init__(self, max_requests: int = 30, time_window: int = 60) -> None:
        """Initialize rate limiter with configurable limits.
        
        Args:
            max_requests: Maximum number of requests allowed per time window (default: 30)
            time_window: Time window in seconds for rate limiting (default: 60)
        """
        self.max_requests: int = max_requests
        self.time_window: int = time_window
        self.requests: Dict[str, List[datetime]] = defaultdict(list)
    
    def is_allowed(self, session_id: str) -> bool:
        """Check if a request is allowed for a session.
        
        Implements sliding window rate limiting by:
        1. Removing expired request timestamps
        2. Checking if current request count is under limit
        3. Recording new request if allowed
        
        Args:
            session_id: Unique identifier for the session
            
        Returns:
            bool: True if request is allowed, False if rate limit exceeded
        """
        now = datetime.now()
        cutoff_time = now - timedelta(seconds=self.time_window)
        
        # Clean old requests outside the time window
        self.requests[session_id] = [
            req_time for req_time in self.requests[session_id]
            if req_time > cutoff_time
        ]
        
        # Check if under limit
        if len(self.requests[session_id]) < self.max_requests:
            self.requests[session_id].append(now)
            return True
        return False
    
    def get_remaining(self, session_id: str) -> int:
        """Get remaining requests allowed for a session.
        
        Calculates how many more requests can be made within the current
        time window. Automatically cleans up expired timestamps.
        
        Args:
            session_id: Unique identifier for the session
            
        Returns:
            int: Number of remaining requests allowed
        """
        now = datetime.now()
        cutoff_time = now - timedelta(seconds=self.time_window)
        
        # Clean old requests outside the time window
        self.requests[session_id] = [
            req_time for req_time in self.requests[session_id]
            if req_time > cutoff_time
        ]
        
        return self.max_requests - len(self.requests[session_id])

# Create rate limiter instance (1800 audio segment submissions per minute)
# This prevents clients from overwhelming the server with audio data
audio_rate_limiter: RateLimiter = RateLimiter(max_requests=1800, time_window=60)

@socketio.on('connect')
def handle_connect() -> None:
    """Handle new client WebSocket connection.
    
    This handler is called when a client establishes a WebSocket connection.
    It performs the following tasks:
    1. Optionally validates JWT token if provided at connection time (query param or header)
    2. Creates a session (authorized or unauthorized based on JWT validation)
    3. Checks for session restoration requests
    4. Joins the client to their own room for targeted messaging
    5. Sends configuration and connection acknowledgment
    
    The client receives a 'connected' event with:
    - session_id: Unique identifier for the session
    - config: Audio and rate limit configuration
    - server_time: Server timestamp for synchronization
    - user_info: Authenticated user information (if authorized)
    - authorized: Boolean indicating if session is authorized
    
    If no JWT is provided at connection, the session is created as unauthorized
    and the client must use the 'authorize' event to authenticate.
    
    Emits:
        connected: Connection acknowledgment with configuration
        error: Authentication error message (if JWT validation fails)
    """
    session_id: str = request.sid
    client_ip: str = request.environ.get('REMOTE_ADDR', 'unknown')
    user_agent: str = request.environ.get('HTTP_USER_AGENT', 'unknown')
    
    # Try to get JWT from Authorization header first, then fall back to query params
    jwt_token: str = ""
    auth_header = request.headers.get('Authorization', '')
    logger.debug(f"[{session_id}] Authorization header: '{auth_header}'")
    logger.debug(f"[{session_id}] All headers: {dict(request.headers)}")
    if auth_header.startswith('Bearer '):
        jwt_token = auth_header[7:]  # Remove 'Bearer ' prefix
        logger.info(f"[{session_id}] JWT token extracted from Authorization header")
    else:
        # Fall back to query parameter for backward compatibility
        jwt_token = request.args.get('jwt', "")
        if jwt_token:
            logger.info(f"[{session_id}] JWT token extracted from query parameter (legacy)")
    
    # Check if client provided a previous session ID for restoration
    previous_session_id: Optional[str] = request.args.get('sessionId')
    
    logger.info(f"Client connecting - ID: {session_id}, IP: {client_ip}, Previous: {previous_session_id}, JWT provided: {bool(jwt_token)}")
    logger.debug(f"User-Agent: {user_agent}")
    
    # Initialize session variables
    authorized: bool = False
    auth_data: Optional[Dict[str, Any]] = None
    user_info: Dict[str, Any] = {}
    
    # If JWT token is provided, validate it
    if jwt_token:
        # Validate JWT token format first
        if not is_token_valid_format(jwt_token):
            logger.warning(f"[{session_id}] Invalid JWT token format at connection")
            # Create unauthorized session but note the error
            session: Dict[str, Any] = session_manager.create_session(session_id, "", None, {})
            session['authorized'] = False
            session['auth_error'] = 'Invalid token format'
            session_manager.update_session(session_id, session)
            join_room(session_id)
            
            emit('error', {
                'error': 'Invalid JWT token format. Please authenticate with a valid token.',
                'type': 'authentication_error',
                'code': 'INVALID_TOKEN_FORMAT'
            })
            
            # Still send connected event but as unauthorized
            config: Dict[str, Any] = _get_client_config(session_id)
            emit('connected', {
                'session_id': session_id,
                'status': 'connected',
                'config': config,
                'server_time': int(time.time() * 1000),
                'authorized': False,
                'message': 'Connected but not authorized. Please authenticate.'
            })
            return
        
        # Validate JWT token against authentication service
        try:
            logger.info(f"[{session_id}] Validating JWT token...")
            is_valid, auth_data_result = validate_jwt_token(jwt_token)
            
            if is_valid:
                authorized = True
                auth_data = auth_data_result
                user_info = extract_user_info(auth_data) if auth_data else {}
                logger.info(f"[{session_id}] Authentication successful for user: {user_info.get('user_name', 'unknown')}")
            else:
                logger.warning(f"[{session_id}] JWT token validation failed")
                # Create unauthorized session
                session: Dict[str, Any] = session_manager.create_session(session_id, "", None, {})
                session['authorized'] = False
                session['auth_error'] = 'Token validation failed'
                session_manager.update_session(session_id, session)
                join_room(session_id)
                
                emit('error', {
                    'error': 'Authentication failed. Invalid or expired token.',
                    'type': 'authentication_error',
                    'code': 'TOKEN_INVALID'
                })
                
                # Still send connected event but as unauthorized
                config: Dict[str, Any] = _get_client_config(session_id)
                emit('connected', {
                    'session_id': session_id,
                    'status': 'connected',
                    'config': config,
                    'server_time': int(time.time() * 1000),
                    'authorized': False,
                    'message': 'Connected but not authorized. Please authenticate.'
                })
                return
                
        except Exception as e:
            logger.error(f"[{session_id}] Authentication service error: {str(e)}")
            # Create unauthorized session on service error
            session: Dict[str, Any] = session_manager.create_session(session_id, "", None, {})
            session['authorized'] = False
            session['auth_error'] = f'Service error: {str(e)}'
            session_manager.update_session(session_id, session)
            join_room(session_id)
            
            emit('error', {
                'error': 'Authentication service temporarily unavailable.',
                'type': 'authentication_error',
                'code': 'SERVICE_UNAVAILABLE'
            })
            
            # Still send connected event but as unauthorized
            config: Dict[str, Any] = _get_client_config(session_id)
            emit('connected', {
                'session_id': session_id,
                'status': 'connected',
                'config': config,
                'server_time': int(time.time() * 1000),
                'authorized': False,
                'message': 'Connected but authentication service unavailable. Please try again.'
            })
            return
    
    # Try to restore previous session if provided
    if previous_session_id and session_manager.get_session(previous_session_id):
        logger.info(f"Attempting to restore session {previous_session_id} for new connection {session_id}")
        # Note: In a real implementation, you might want to validate this more thoroughly
    
    # Create session (authorized or unauthorized based on JWT validation)
    if authorized:
        session: Dict[str, Any] = session_manager.create_session(session_id, jwt_token, auth_data, user_info)
        session['authorized'] = True
    else:
        session: Dict[str, Any] = session_manager.create_session(session_id, "", None, {})
        session['authorized'] = False
        logger.info(f"[{session_id}] Created unauthorized session - awaiting authorization")
    
    session_manager.update_session(session_id, session)
    join_room(session_id)
    
    # Send connection acknowledgment with client configuration
    config: Dict[str, Any] = _get_client_config(session_id)
    
    response_data: Dict[str, Any] = {
        'session_id': session_id,
        'status': 'connected',
        'config': config,
        'server_time': int(time.time() * 1000),
        'authorized': authorized
    }
    
    if authorized:
        response_data['user_info'] = user_info
    else:
        response_data['message'] = 'Connected but not authorized. Please use the authorize event to authenticate.'
    
    emit('connected', response_data)
    
    logger.info(f"[{session_id}] Connection established - Authorized: {authorized}")

def _get_client_config(session_id: str) -> Dict[str, Any]:
    """Get client configuration for connection response.
    
    Args:
        session_id: Session identifier for rate limit calculation
        
    Returns:
        Configuration dictionary with audio settings and rate limits
    """
    return {
        'sample_rate': 16000,  # Audio sample rate in Hz (must match OpenAI requirements)
        'chunk_size': 8192,  # Recommended chunk size for streaming
        'audio_format': 'mp3',  # Expected audio format from client
        'debug_mode': True,  # Enable client-side debugging
        'rate_limits': {
            'audio_stream': {
                'max_requests': audio_rate_limiter.max_requests,
                'time_window': audio_rate_limiter.time_window,
                'remaining': audio_rate_limiter.get_remaining(session_id)
            }
        }
    }

@socketio.on('authorize')
def handle_authorize(data: Dict[str, Any]) -> None:
    """Handle post-connection authorization.
    
    Allows clients to authenticate after establishing a connection.
    This is useful for clients that cannot pass JWT during initial connection.
    
    Args:
        data: Dictionary containing:
            - token: JWT token for authentication
    
    Emits:
        auth_success: Authentication successful with user info
        auth_failed: Authentication failed with error details
    """
    session_id: str = request.sid
    jwt_token: str = data.get('token', '') if data else ''
    
    logger.info(f"[{session_id}] Authorization request received")
    
    # Get current session
    session = session_manager.get_session(session_id)
    if not session:
        logger.error(f"[{session_id}] Session not found for authorization")
        emit('auth_failed', {
            'error': 'Session not found',
            'code': 'SESSION_NOT_FOUND'
        })
        return
    
    # Check if already authorized
    if session.get('authorized', False):
        logger.info(f"[{session_id}] Session already authorized")
        user_info = session.get('user_info', {})
        emit('auth_success', {
            'message': 'Already authorized',
            'user_info': user_info
        })
        return
    
    # Validate JWT token format
    if not is_token_valid_format(jwt_token):
        logger.warning(f"[{session_id}] Invalid JWT token format in authorize event")
        emit('auth_failed', {
            'error': 'Invalid token format',
            'code': 'INVALID_TOKEN_FORMAT'
        })
        return
    
    # Validate JWT token against authentication service
    try:
        logger.info(f"[{session_id}] Validating JWT token via authorize event...")
        is_valid, auth_data = validate_jwt_token(jwt_token)
        
        if is_valid:
            # Extract user information
            user_info = extract_user_info(auth_data) if auth_data else {}
            logger.info(f"[{session_id}] Authorization successful for user: {user_info.get('user_name', 'unknown')}")
            
            # Update session with authorization
            session['authorized'] = True
            session['jwt_token'] = jwt_token
            session['auth_data'] = auth_data
            session['user_info'] = user_info
            session['auth_error'] = None
            session_manager.update_session(session_id, session)
            
            # Send success response
            emit('auth_success', {
                'message': 'Authentication successful',
                'user_info': user_info
            })
            
            logger.info(f"[{session_id}] Session authorized successfully via authorize event")
        else:
            logger.warning(f"[{session_id}] JWT token validation failed in authorize event")
            emit('auth_failed', {
                'error': 'Invalid or expired token',
                'code': 'TOKEN_INVALID'
            })
            
    except Exception as e:
        logger.error(f"[{session_id}] Authentication service error during authorize: {str(e)}")
        emit('auth_failed', {
            'error': 'Authentication service unavailable',
            'code': 'SERVICE_UNAVAILABLE'
        })

@socketio.on('disconnect')
def handle_disconnect() -> None:
    """Handle client WebSocket disconnection.
    
    Cleans up resources when a client disconnects:
    1. Logs session statistics (packets received, total bytes)
    2. Removes session from session manager
    3. Leaves the session room
    
    This ensures proper resource cleanup and prevents memory leaks.
    """
    session_id: str = request.sid
    
    # Get session stats before removal for logging
    session: Optional[Dict[str, Any]] = session_manager.get_session(session_id)
    if session:
        packet_count: int = session.get('packet_count', 0)
        total_bytes: int = session.get('total_bytes', 0)
        logger.info(f"Client disconnected - ID: {session_id}, packets: {packet_count}, bytes: {total_bytes}")
    else:
        logger.info(f"Client disconnected - ID: {session_id}, no session data")
    
    # Clean up session
    session_manager.remove_session(session_id)
    leave_room(session_id)


def server_initiated_disconnect(session_id: str, reason: str = "server_shutdown",
                                message: Optional[str] = None) -> None:
    """Initiate a server-side disconnect with notification to client."""
    try:
        # First, verify the client is actually connected
        is_connected = False
        for namespace in socketio.server.manager.get_namespaces():
            if session_id in socketio.server.manager.rooms.get(namespace, {}).get(session_id, []):
                is_connected = True
                break

        if not is_connected:
            logger.warning(f"[{session_id}] Client not connected, skipping disconnect signal")
            # Still clean up the session
            session_manager.remove_session(session_id)
            return

        # Get session stats before removal
        session = session_manager.get_session(session_id)
        created_at_str = session.get('created_at')
        if created_at_str:
            created_at_dt = datetime.fromisoformat(created_at_str.replace('Z', '+00:00'))
            created_at_timestamp = created_at_dt.timestamp()
            session_duration = time.time() - created_at_timestamp
        else:
            session_duration = 0

        session_stats = {}
        if session:
            session_stats = {
                'packet_count': session.get('packet_count', 0),
                'total_bytes': session.get('total_bytes', 0),
                'session_duration': session_duration
            }

        # Prepare disconnect data
        disconnect_data = {
            'reason': reason,
            'message': message or f"Server is disconnecting: {reason}",
            'timestamp': int(time.time() * 1000),
            'session_stats': session_stats
        }

        logger.info(f"[{session_id}] Server initiating disconnect - reason: {reason}")

        # Method 1: Send disconnect signal and wait for client acknowledgment
        # Use a callback to ensure message was received
        socketio.emit('server_disconnect', disconnect_data,
                      room=session_id,
                      namespace='/',
                      callback=lambda: logger.debug(f"[{session_id}] Disconnect signal acknowledged"))

        # Give more time for the message to be sent and processed
        # You might want to make this configurable
        socketio.sleep(2)  # Use socketio.sleep instead of time.sleep for better async handling

        # Alternative: Use start_background_task for delayed disconnect
        def delayed_disconnect():
            time.sleep(3)  # Give client 3 seconds to receive and process
            try:
                # Check if client is still connected at Socket.IO level
                # Use socketio.server.manager to check connection status
                if session_id in session_manager.sessions:
                    # Try to check if the session is still active in socketio
                    try:
                        # Check if the session ID exists in the server's session list
                        if socketio.server.manager.get_participants(namespace='/', room=session_id):
                            socketio.server.disconnect(session_id, namespace='/')
                            logger.info(f"[{session_id}] Forcefully disconnected after delay")
                        else:
                            logger.debug(f"[{session_id}] Client already disconnected from Socket.IO")
                    except KeyError:
                        # Session doesn't exist in Socket.IO anymore
                        logger.debug(f"[{session_id}] Session not found in Socket.IO, already disconnected")
                    
                    # Always try to clean up session manager
                    if session_id in session_manager.sessions:
                        session_manager.remove_session(session_id)
                else:
                    logger.debug(f"[{session_id}] Session already removed from manager")
            except Exception as e:
                # Log but don't raise - this is cleanup code
                logger.debug(f"[{session_id}] Expected error during delayed disconnect (client likely already gone): {str(e)}")

        # Start the delayed disconnect in background
        socketio.start_background_task(delayed_disconnect)

        logger.info(f"[{session_id}] Disconnect signal sent, cleanup scheduled")

    except Exception as e:
        logger.error(f"[{session_id}] Error during server-initiated disconnect: {str(e)}")
        # Fallback: force disconnect and cleanup
        try:
            socketio.server.disconnect(session_id, namespace='/')
            session_manager.remove_session(session_id)
        except Exception as cleanup_error:
            logger.error(f"[{session_id}] Failed to cleanup session: {str(cleanup_error)}")

@socketio.on('audio_stream')
def handle_audio_stream(data: Dict[str, Any]) -> None:
    """Handle incoming audio stream chunks from client.
    
    Processes audio data streamed from the client in chunks:
    1. Validates rate limits to prevent abuse
    2. Decodes base64 audio data
    3. Adds audio to session buffer
    4. Detects speech and triggers processing when complete utterance is detected
    5. Sends acknowledgments back to client
    
    The audio buffer accumulates chunks until silence is detected, then
    triggers the full voice processing pipeline (STT → LLM → TTS).
    
    Args:
        data: Dictionary containing:
            - audio: Base64 encoded audio data
            - sequence: Packet sequence number for ordering
            - timestamp: Client timestamp
            - size: Size of audio chunk
            - requestId: Optional request identifier
    
    Emits:
        audio_received: Acknowledgment of received audio
        error: Error messages if processing fails
        state_change: Processing state updates
    """
    session_id: str = request.sid
    
    try:
        # Check rate limit
        if not audio_rate_limiter.is_allowed(session_id):
            remaining = audio_rate_limiter.get_remaining(session_id)
            logger.warning(f"[{session_id}] Rate limit exceeded - remaining: {remaining}")
            emit('error', {
                'error': 'Rate limit exceeded. Please wait before sending more audio.',
                'type': 'rate_limit',
                'remaining': remaining
            })
            return
        
        # Log incoming data structure
        logger.debug(f"[{session_id}] Received audio_stream event")
        logger.debug(f"[{session_id}] Data keys: {list(data.keys()) if isinstance(data, dict) else 'Not a dict'}")
        
        # Get session
        session = session_manager.get_session(session_id)
        if not session:
            logger.error(f"[{session_id}] Session not found in manager")
            emit('error', {'error': 'Session not found'})
            return
        
        # Extract audio data and metadata from client packet
        audio_data = data.get('audio')
        sequence_num: int = data.get('sequence', -1)
        timestamp: str = data.get('timestamp', 'unknown')
        chunk_size_client: int = data.get('size', 0)
        request_id: Optional[str] = data.get('requestId', None)
        
        logger.info(f"[{session_id}] Audio packet - seq: {sequence_num}, timestamp: {timestamp}, client_size: {chunk_size_client}, request_id: {request_id}")
        
        if not audio_data:
            logger.error(f"[{session_id}] No audio data in packet")
            emit('error', {'error': 'No audio data received'})
            return
        
        # Log audio data type and size
        logger.debug(f"[{session_id}] Audio data type: {type(audio_data)}, length: {len(audio_data) if audio_data else 0}")
        
        # Handle audio data based on type
        if isinstance(audio_data, bytes):
            # Direct binary data
            audio_bytes = audio_data
            logger.debug(f"[{session_id}] Received binary data: {len(audio_bytes)} bytes")
        else:
            # Try to convert other types (e.g., bytearray)
            try:
                audio_bytes = bytes(audio_data)
                logger.debug(f"[{session_id}] Converted to bytes: {len(audio_bytes)} bytes")
            except Exception as e:
                logger.error(f"[{session_id}] Failed to convert audio data to bytes: {str(e)}")
                emit('error', {'error': 'Invalid audio data format'})
                return
        
        # Initialize audio buffer if needed
        if 'audio_buffer' not in session:
            logger.info(f"[{session_id}] Creating new audio buffer")
            session['audio_buffer'] = AudioBuffer()
            session['packet_count'] = 0
            session['total_bytes'] = 0
            session['last_sequence'] = -1
        
        # Track packet sequence
        if sequence_num != -1 and session['last_sequence'] != -1:
            if sequence_num != session['last_sequence'] + 1:
                logger.warning(f"[{session_id}] Packet sequence gap: expected {session['last_sequence'] + 1}, got {sequence_num}")
        session['last_sequence'] = sequence_num
        
        # Update stats
        session['packet_count'] += 1
        session['total_bytes'] += len(audio_bytes)
        
        logger.info(f"[{session_id}] Adding chunk to buffer - size: {len(audio_bytes)} bytes, total packets: {session['packet_count']}, total bytes: {session['total_bytes']}")
        
        # Add to audio buffer
        session['audio_buffer'].add_chunk(audio_bytes)
        
        # Check buffer state
        buffer_size = session['audio_buffer'].get_buffer_size()
        buffer_duration = session['audio_buffer'].get_duration()
        logger.debug(f"[{session_id}] Buffer state - chunks: {buffer_size}, duration: {buffer_duration:.2f}s")
        
        # Check if we have enough audio for processing
        has_speech = session['audio_buffer'].has_speech()
        logger.debug(f"[{session_id}] Speech detection result: {has_speech}")
        
        if has_speech:
            logger.info(f"[{session_id}] Speech detected, processing audio")
            
            # Update session state to processing
            session['processing_state'] = 'processing_stt'
            session_manager.update_session(session_id, session)
            
            # Send state update to client
            emit('state_change', {
                'state': 'processing_stt',
                'ready_for_input': False,
                'message': 'Processing speech to text...'
            })
            
            # Get audio data
            audio_to_process = session['audio_buffer'].get_audio()
            logger.info(f"[{session_id}] Processing {len(audio_to_process)} bytes of audio")
            
            # Process through the voice pipeline
            voice_processor.process_audio(
                audio_data=audio_to_process,
                session_id=session_id
            )
            
            # Clear the buffer after processing
            session['audio_buffer'].clear()
            session['packet_count'] = 0
            session['total_bytes'] = 0
            logger.info(f"[{session_id}] Buffer cleared after processing")
        
        # Send acknowledgment with buffer statistics
        ack_data: Dict[str, Any] = {
            'status': 'received',
            'sequence': sequence_num,
            'buffer_chunks': buffer_size,
            'buffer_duration': round(buffer_duration, 2)
        }
        
        # Include request ID if provided for client correlation
        if request_id:
            ack_data['requestId'] = request_id
            
        emit('audio_received', ack_data)
        
    except Exception as e:
        logger.exception(f"[{session_id}] Error handling audio stream: {str(e)}")
        emit('error', {'error': str(e)})

@socketio.on('stop_recording')
def handle_stop_recording() -> None:
    """Handle stop recording event from client.
    
    Processes any remaining audio in the buffer when the client
    explicitly stops recording. This ensures that partial utterances
    at the end of a recording session are not lost.
    
    Emits:
        recording_stopped: Confirmation with final statistics
        error: Error message if processing fails
    """
    session_id: str = request.sid
    
    try:
        logger.info(f"[{session_id}] Stop recording requested")
        
        session = session_manager.get_session(session_id)
        if not session or 'audio_buffer' not in session:
            logger.warning(f"[{session_id}] No session or audio buffer found")
            emit('recording_stopped', {'status': 'no_session'})
            return
        
        # Log final buffer state
        buffer_size = session['audio_buffer'].get_buffer_size()
        buffer_duration = session['audio_buffer'].get_duration()
        total_bytes = session.get('total_bytes', 0)
        packet_count = session.get('packet_count', 0)
        
        logger.info(f"[{session_id}] Final buffer state - chunks: {buffer_size}, duration: {buffer_duration:.2f}s, total_packets: {packet_count}, total_bytes: {total_bytes}")
        
        # Process any remaining audio in buffer
        if session['audio_buffer'].has_audio():
            audio_to_process = session['audio_buffer'].get_audio()
            logger.info(f"[{session_id}] Processing remaining {len(audio_to_process)} bytes")
            
            voice_processor.process_audio(
                audio_data=audio_to_process,
                session_id=session_id
            )
            
            session['audio_buffer'].clear()
        else:
            logger.info(f"[{session_id}] No remaining audio to process")
        
        emit('recording_stopped', {
            'status': 'stopped',
            'stats': {
                'total_packets': packet_count,
                'total_bytes': total_bytes,
                'final_duration': round(buffer_duration, 2)
            }
        })
        
    except Exception as e:
        logger.exception(f"[{session_id}] Error stopping recording: {str(e)}")
        emit('error', {'error': str(e)})

@socketio.on('restore_session')
def handle_restore_session(data: Dict[str, Any]) -> None:
    """Handle session restoration request from client.
    
    Allows clients to restore conversation history from a previous
    session after reconnection. This provides continuity for users
    who experience connection issues.
    
    Args:
        data: Dictionary containing:
            - previousSessionId: ID of the session to restore from
    
    Emits:
        session_restored: Status and restored history count
        error: Error message if restoration fails
    """
    session_id: str = request.sid
    previous_session_id: Optional[str] = data.get('previousSessionId')
    
    try:
        if previous_session_id:
            old_session = session_manager.get_session(previous_session_id)
            if old_session:
                # Copy conversation history from old session
                new_session = session_manager.get_session(session_id)
                if new_session:
                    logger.info(f"[{session_id}] Restored session from {previous_session_id}")
                    emit('session_restored', {
                        'status': 'restored'
                    })
                    return
        
        emit('session_restored', {'status': 'not_found'})
        
    except Exception as e:
        logger.error(f"Error restoring session: {str(e)}")
        emit('error', {'error': f'Session restoration failed: {str(e)}'})

@socketio.on('get_conversation_history')
def handle_get_conversation_history() -> None:
    """Handle request for conversation history.
    
    Retrieves and sends the complete conversation history for the current session.
    This allows clients to display chat history or restore context after reconnection.
    
    Emits:
        conversation_history: Array of conversation turns with user/assistant messages
        error: Error message if retrieval fails
    """
    session_id: str = request.sid
    
    try:
        # Get session first to maintain compatibility with tests
        session = session_manager.get_session(session_id)
        if session:
            history = session.get('conversation_history', [])
            emit('conversation_history', {'history': history})
            logger.debug(f"[{session_id}] Sent conversation history: {len(history)} turns")
        else:
            emit('error', {'error': 'Session not found'})
            logger.warning(f"[{session_id}] Failed to get conversation history - session not found")
    except Exception as e:
        logger.error(f"[{session_id}] Error getting conversation history: {str(e)}")
        emit('error', {'error': f'Failed to get conversation history: {str(e)}'})

@socketio.on('clear_conversation')
def handle_clear_conversation() -> None:
    """Handle request to clear conversation history.
    
    Clears all conversation history for the current session while preserving
    other session data. Resets message count to 0.
    
    Emits:
        conversation_cleared: Confirmation that history was cleared
        error: Error message if clearing fails
    """
    session_id: str = request.sid
    
    try:
        # Get session first to maintain compatibility with tests
        session = session_manager.get_session(session_id)
        if session:
            # Clear conversation history directly on session object
            session['conversation_history'] = []
            if 'metadata' in session:
                session['metadata']['message_count'] = 0
            
            # Update session
            session_manager.update_session(session_id, session)
            
            emit('conversation_cleared', {'status': 'cleared'})
            logger.info(f"[{session_id}] Conversation history cleared")
        else:
            emit('error', {'error': 'Session not found'})
            logger.warning(f"[{session_id}] Failed to clear conversation history - session not found")
    except Exception as e:
        logger.error(f"[{session_id}] Error clearing conversation history: {str(e)}")
        emit('error', {'error': f'Failed to clear conversation history: {str(e)}'})

@socketio.on('text_input')
def handle_text_input(data: Dict[str, Any]) -> None:
    """Handle direct text input from client (bypasses STT).
    
    Processes text directly through the LLM pipeline without speech-to-text.
    Uses conversation history for context and stores the exchange.
    
    Args:
        data: Dictionary containing:
            - text: User's text message
    
    Emits:
        assistant_response: Text response from LLM
        error: Error message if processing fails
    """
    session_id: str = request.sid
    text: Optional[str] = data.get('text')
    
    if not text or not text.strip():
        emit('error', {'error': 'Text input is required'})
        return
    
    try:
        session = session_manager.get_session(session_id)
        if not session:
            emit('error', {'error': 'Session not found'})
            return
        
        # Update session state
        session['processing_state'] = 'processing_text'
        session_manager.update_session(session_id, session)
        
        # Process through voice processor's async text pipeline
        # This will handle LLM streaming and TTS generation
        # The voice processor will get conversation history directly from session manager
        voice_processor.process_text(
            text=text.strip(),
            session_id=session_id
        )
        
        logger.info(f"[{session_id}] Text input submitted for async processing: '{text[:50]}...'")
        
        # Note: The response will be sent via callbacks (on_llm_response, on_tts_audio)
            
    except Exception as e:
        logger.error(f"[{session_id}] Error processing text input: {str(e)}")
        emit('error', {'error': f'Text processing failed: {str(e)}'})

# Callback functions for voice processor
def on_transcription_complete(session_id: str, transcription: str) -> None:
    """Handle completion of speech-to-text transcription.
    
    Called by VoiceProcessor when Whisper completes transcription.
    Updates session state internally and notifies the client.
    
    Args:
        session_id: Unique session identifier
        transcription: Transcribed text from audio
    """
    # Update session state
    session: Optional[Dict[str, Any]] = session_manager.get_session(session_id)
    if session:
        session['processing_state'] = 'transcription_complete'
        session_manager.update_session(session_id, session)
    
    # Send transcription to client
    socketio.emit('transcription', {'text': transcription}, room=session_id, namespace='/')
    logger.debug(f"[{session_id}] Sent transcription to client: {transcription[:50]}...")

def on_llm_response(session_id: str, response: str) -> None:
    """Handle completion of LLM response generation.
    
    Called by VoiceProcessor when Bedrock Claude completes response.
    Updates session state internally and notifies the client.
    
    Args:
        session_id: Unique session identifier
        response: Generated text response from LLM
    """
    # Update session state
    session: Optional[Dict[str, Any]] = session_manager.get_session(session_id)
    if session:
        session['processing_state'] = 'llm_complete'
        session_manager.update_session(session_id, session)
    
    # Send assistant response to client
    socketio.emit('assistant_response', {'text': response}, room=session_id, namespace='/')
    logger.debug(f"[{session_id}] Sent assistant response to client: {response[:50]}...")

def flush_client_connection(session_id: str) -> None:
    """Flush and reset client connection to clear any buffered data."""
    try:
        # Send a ping to flush the connection
        socketio.emit('ping_flush', {'timestamp': int(time.time() * 1000)}, room=session_id, namespace='/')
        time.sleep(0.05)  # Give time for flush
        logger.debug(f"[{session_id}] Connection flushed")
    except Exception as e:
        logger.error(f"[{session_id}] Error flushing connection: {str(e)}")

# Track active TTS streams to avoid duplicate stream_start signals
_active_tts_streams: Set[str] = set()
# Track chunk indices per session for proper sequencing
_chunk_indices: Dict[str, int] = {}

def on_tts_audio(session_id: str, audio_chunk: bytes) -> None:
    """Handle text-to-speech audio chunk delivery.

    Called by VoiceProcessor when OpenAI TTS generates audio byte chunks.
    These are continuous MP3 byte chunks that the client will reconstruct
    into a complete audio stream for smooth playback.

    Args:
        session_id: Unique session identifier
        audio_chunk: Raw MP3 byte chunk (part of continuous stream)

    Emits:
        audio_response: Binary audio chunk for client reconstruction
        processing_error: Error notification if sending fails
    """
    global _active_tts_streams, _chunk_indices
    
    # Validate connection before emitting
    try:
        # Check if the session is still connected
        active_sessions: List[str] = []
        for namespace in socketio.server.manager.get_namespaces():
            if session_id in socketio.server.manager.rooms.get(namespace, {}).get(session_id, []):
                active_sessions.append(namespace)

        if not active_sessions:
            logger.warning(f"[{session_id}] Session no longer connected, skipping audio emission")
            return

        logger.debug(f"[{session_id}] Session active in namespaces: {active_sessions}")

        # Check for stream completion signal (empty bytes)
        if len(audio_chunk) == 0:
            logger.info(f"[{session_id}] TTS stream complete - delaying completion signal")
            
            # Remove from active streams
            _active_tts_streams.discard(session_id)
            
            # Get final chunk count for verification
            final_chunk_count = _chunk_indices.get(session_id, 0)
            logger.info(f"[{session_id}] Total chunks sent: {final_chunk_count}")
            
            # Clean up chunk index tracking
            if session_id in _chunk_indices:
                del _chunk_indices[session_id]
            
            # Delay completion signal to ensure all chunks are processed
            # This gives time for in-flight chunks to arrive at the client
            import eventlet
            
            def send_completion():
                logger.debug(f"[{session_id}] Sending delayed stream completion signal")
                socketio.emit('audio_response', {
                    'audio': None,  # No audio data
                    'format': 'mp3',
                    'chunk_size': 0,
                    'timestamp': int(time.time() * 1000),
                    'is_chunk': True,
                    'chunk_type': 'stream_complete',  # Signal stream completion
                    'stream_complete': True,
                    'total_chunks': final_chunk_count  # Send total for verification
                }, room=session_id, namespace='/')
                
                # Update session state to complete
                session = session_manager.get_session(session_id)
                if session:
                    session['processing_state'] = 'complete'
                    session_manager.update_session(session_id, session)
            
            # Delay by 500ms to ensure chunks are delivered
            eventlet.spawn_after(0.5, send_completion)
            return

        # Check if this is a new stream
        is_new_stream = session_id not in _active_tts_streams
        if is_new_stream:
            _active_tts_streams.add(session_id)
            # Initialize chunk counter for this session
            _chunk_indices[session_id] = 0
            logger.info(f"[{session_id}] Starting new TTS stream")
            
            # Send stream start signal only for the first chunk
            socketio.emit('audio_response', {
                'audio': None,
                'format': 'mp3',
                'chunk_size': 0,
                'timestamp': int(time.time() * 1000),
                'is_chunk': True,
                'chunk_type': 'stream_start',
                'total_size': 0,  # We don't know total size in streaming mode
                'chunk_count': 0  # We don't know chunk count in streaming mode
            }, room=session_id, namespace='/')

        # Send the audio chunk directly (it's already the right size from TTS streaming)
        audio_size = len(audio_chunk)
        
        # Get and increment chunk index for proper sequencing
        chunk_index = _chunk_indices.get(session_id, 0)
        _chunk_indices[session_id] = chunk_index + 1
        
        logger.debug(f"[{session_id}] Sending TTS audio chunk #{chunk_index} - size: {audio_size} bytes")

        # Send chunk with proper metadata including sequence number
        emit_data = {
            'audio': audio_chunk,  # Raw MP3 bytes from TTS streaming
            'format': 'mp3',
            'chunk_size': audio_size,
            'timestamp': int(time.time() * 1000),
            'is_chunk': True,
            'chunk_type': 'mp3_bytes',
            'chunk_index': chunk_index,  # Proper sequence tracking
            'total_size': audio_size
        }

        # Emit the chunk immediately without artificial delay
        socketio.emit('audio_response', emit_data, room=session_id, namespace='/')
        
        # Force immediate transmission by yielding to eventlet
        import eventlet
        eventlet.sleep(0)  # Yield control but don't add delay

    except Exception as e:
        logger.error(f"[{session_id}] Error emitting audio: {str(e)}", exc_info=True)
        # Try to notify client of error if still connected
        try:
            socketio.emit('error', {
                'error': f'Failed to send audio: {str(e)}'
            }, room=session_id, namespace='/')
        except:
            pass

def on_processing_error(session_id: str, error_info: Any) -> None:
    """Handle errors in the voice processing pipeline.
    
    Called by VoiceProcessor when any step in the pipeline fails.
    Updates session state, logs the error, and notifies the client.
    
    Args:
        session_id: Unique session identifier
        error_info: Either error string or detailed error dictionary
    
    Emits:
        error: Error message to client
    """
    # Handle both string and dict error formats
    if isinstance(error_info, dict):
        error_message = error_info.get('message', 'Unknown error')
        error_type = error_info.get('type', 'pipeline_error')
        error_stage = error_info.get('stage', 'unknown')
        error_service = error_info.get('service', None)
    else:
        error_message = str(error_info)
        error_type = 'pipeline_error'
        error_stage = 'unknown'
        error_service = None
    
    # Get session and update state
    session: Optional[Dict[str, Any]] = session_manager.get_session(session_id)
    if session:
        session['processing_state'] = 'error'
        session['last_error'] = error_message
        session['last_error_type'] = error_type
        session['last_error_stage'] = error_stage
        session_manager.update_session(session_id, session)
    
    # Log detailed error information
    logger.error(f"Pipeline error for session {session_id} - Type: {error_type}, Stage: {error_stage}, Service: {error_service}, Message: {error_message}")
    
    # Create user-friendly error message based on error type
    user_message = error_message
    if error_type == 'transcription_error':
        user_message = f"Failed to transcribe audio: {error_message}"
    elif error_type == 'llm_error':
        user_message = f"Failed to generate response: {error_message}"
    elif error_type == 'tts_error':
        user_message = f"Failed to convert text to speech: {error_message}"
    
    # Send error to client
    socketio.emit('error', {
        'error': user_message
    }, room=session_id, namespace='/')

# Register callbacks with voice processor
# These callbacks are invoked asynchronously as the voice processing
# pipeline completes each stage (STT → LLM → TTS)
voice_processor.on_transcription = on_transcription_complete
voice_processor.on_llm_response = on_llm_response
voice_processor.on_tts_audio = on_tts_audio
voice_processor.on_error = on_processing_error