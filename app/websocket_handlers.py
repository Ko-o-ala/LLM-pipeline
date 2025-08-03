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
        - get_conversation_history: Retrieve chat history
        - clear_conversation: Clear chat history
        - ping: Keep connection alive
        - restore_session: Restore previous session
    
    Server → Client:
        - connected: Connection acknowledgment with config
        - audio_received: Audio chunk acknowledgment
        - transcription: STT result
        - assistant_response: LLM response
        - audio_response: TTS audio chunks
        - state_change: Processing state updates
        - error: Error notifications
        - processing_error: Processing pipeline errors
"""

import logging
import base64
import json
import time
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Optional, Any, Callable
from flask import request
from flask_socketio import emit, join_room, leave_room
from . import socketio
from .session_manager import SessionManager
from .audio_buffer import AudioBuffer
from .voice_processor import VoiceProcessor

logger = logging.getLogger(__name__)

# Initialize managers
session_manager: SessionManager = SessionManager()
voice_processor: VoiceProcessor = VoiceProcessor(session_manager=session_manager)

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

# Create rate limiter instance (30 audio submissions per minute)
# This prevents clients from overwhelming the server with audio data
audio_rate_limiter: RateLimiter = RateLimiter(max_requests=30, time_window=60)

@socketio.on('connect')
def handle_connect() -> None:
    """Handle new client WebSocket connection.
    
    This handler is called when a client establishes a WebSocket connection.
    It performs the following tasks:
    1. Creates a new session for the client
    2. Checks for session restoration requests
    3. Joins the client to their own room for targeted messaging
    4. Sends configuration and connection acknowledgment
    
    The client receives a 'connected' event with:
    - session_id: Unique identifier for the session
    - config: Audio and rate limit configuration
    - server_time: Server timestamp for synchronization
    
    Emits:
        connected: Connection acknowledgment with configuration
    """
    session_id: str = request.sid
    client_ip: str = request.environ.get('REMOTE_ADDR', 'unknown')
    user_agent: str = request.environ.get('HTTP_USER_AGENT', 'unknown')
    
    # Check if client provided a previous session ID for restoration
    previous_session_id: Optional[str] = request.args.get('sessionId')
    
    logger.info(f"Client connected - ID: {session_id}, IP: {client_ip}, Previous: {previous_session_id}")
    logger.debug(f"User-Agent: {user_agent}")
    
    # Try to restore previous session if provided
    if previous_session_id and session_manager.get_session(previous_session_id):
        logger.info(f"Attempting to restore session {previous_session_id} for new connection {session_id}")
        # Note: In a real implementation, you might want to validate this more thoroughly
    
    # Create session and join room for targeted messaging
    session: Dict[str, Any] = session_manager.create_session(session_id)
    join_room(session_id)
    
    # Send connection acknowledgment with client configuration
    config: Dict[str, Any] = {
        'sample_rate': 16000,  # Audio sample rate in Hz (must match OpenAI requirements)
        'chunk_size': 4096,  # Recommended chunk size for streaming
        'audio_format': 'webm',  # Expected audio format from client
        'debug_mode': True,  # Enable client-side debugging
        'rate_limits': {
            'audio_stream': {
                'max_requests': audio_rate_limiter.max_requests,
                'time_window': audio_rate_limiter.time_window,
                'remaining': audio_rate_limiter.get_remaining(session_id)
            }
        }
    }
    
    emit('connected', {
        'session_id': session_id,
        'status': 'connected',
        'config': config,
        'server_time': int(time.time() * 1000)
    })
    
    logger.info(f"[{session_id}] Sent config: {config}")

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
        
        # Handle both binary data and legacy base64 strings
        if isinstance(audio_data, str):
            # Legacy base64 handling
            try:
                audio_bytes: bytes = base64.b64decode(audio_data)
                logger.debug(f"[{session_id}] Decoded base64: {len(audio_data)} chars -> {len(audio_bytes)} bytes")
            except Exception as e:
                logger.error(f"[{session_id}] Base64 decode failed: {str(e)}")
                emit('error', {'error': 'Invalid base64 audio data'})
                return
        elif isinstance(audio_data, bytes):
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
                session_id=session_id,
                conversation_history=session.get('conversation_history', [])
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
                session_id=session_id,
                conversation_history=session.get('conversation_history', [])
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

@socketio.on('get_conversation_history')
def handle_get_conversation_history() -> None:
    """Retrieve conversation history for the current session.
    
    Returns the full conversation history including user inputs
    and assistant responses for the current session.
    
    Emits:
        conversation_history: Array of conversation messages
        error: Error message if retrieval fails
    """
    session_id: str = request.sid
    
    try:
        session = session_manager.get_session(session_id)
        if not session:
            emit('error', {'error': 'Session not found'})
            return
        
        history = session.get('conversation_history', [])
        emit('conversation_history', {'history': history})
        
    except Exception as e:
        logger.error(f"Error getting conversation history: {str(e)}")
        emit('error', {'error': str(e)})

@socketio.on('clear_conversation')
def handle_clear_conversation() -> None:
    """Clear conversation history for the current session.
    
    Removes all conversation history while maintaining the session.
    This allows users to start fresh without reconnecting.
    
    Emits:
        conversation_cleared: Confirmation of cleared history
        error: Error message if clearing fails
    """
    session_id: str = request.sid
    
    try:
        session = session_manager.get_session(session_id)
        if session:
            session['conversation_history'] = []
            emit('conversation_cleared', {'status': 'cleared'})
        
    except Exception as e:
        logger.error(f"Error clearing conversation: {str(e)}")
        emit('error', {'error': str(e)})

@socketio.on('text_input')
def handle_text_input(data: Dict[str, Any]) -> None:
    """Handle direct text input from client (bypassing STT).
    
    Allows clients to send text directly to the LLM without
    going through speech-to-text. Useful for testing or when
    audio input is not available.
    
    Args:
        data: Dictionary containing:
            - text: The input text to process
            - requestId: Optional request identifier
    
    Emits:
        transcription: Echo of the input text
        assistant_response: LLM response
        audio_response: TTS audio if enabled
        error: Error message if processing fails
    """
    session_id: str = request.sid
    
    try:
        text_input: str = data.get('text', '').strip()
        request_id: Optional[str] = data.get('requestId', None)
        
        if not text_input:
            emit('error', {'error': 'No text provided'})
            return
            
        logger.info(f"[{session_id}] Received text input: {text_input[:100]}...")
        
        # Get session
        session = session_manager.get_session(session_id)
        if not session:
            logger.error(f"[{session_id}] Session not found")
            emit('error', {'error': 'Session not found'})
            return
        
        # Emit transcription event to mirror audio flow
        emit('transcription', {
            'text': text_input,
            'timestamp': str(int(time.time() * 1000)),
            'source': 'text_input'
        })
        
        # Update state
        emit('state_change', {
            'state': 'processing_llm',
            'ready_for_input': False,
            'message': 'Processing with language model...'
        })
        
        # Process through voice pipeline (skipping STT)
        conversation_history = session.get('conversation_history', [])
        
        # Call LLM service directly
        from .llm_service import LLMService
        from .speech_service import SpeechService
        
        llm_service = LLMService()
        speech_service = SpeechService()
        
        try:
            # Get LLM response
            llm_response = llm_service.generate_response_sync(text_input, conversation_history)
            
            if not llm_response:
                raise ValueError("Failed to generate LLM response")
            
            # Update conversation history
            conversation_history.append({"role": "user", "content": text_input})
            conversation_history.append({"role": "assistant", "content": llm_response})
            session['conversation_history'] = conversation_history
            session_manager.update_session(session_id, session)
            
            # Emit LLM response
            emit('assistant_response', {
                'text': llm_response,
                'timestamp': str(int(time.time() * 1000))
            })
            
            # Update state for TTS
            emit('state_change', {
                'state': 'processing_tts',
                'ready_for_input': False,
                'message': 'Converting text to speech...'
            })
            
            # Generate TTS
            audio_data = speech_service.text_to_speech_sync(llm_response)
            
            if audio_data:
                # Send binary audio data directly
                emit('audio_response', {
                    'audio': audio_data,  # Send binary data directly
                    'format': 'mp3',
                    'chunk_size': len(audio_data),
                    'timestamp': int(time.time() * 1000)
                })
            
            # Mark as complete
            emit('state_change', {
                'state': 'pending',
                'ready_for_input': True,
                'message': 'Ready for new input'
            })
            
        except Exception as e:
            logger.exception(f"[{session_id}] Error in text processing pipeline: {str(e)}")
            
            # Determine error type
            error_details = {
                'message': str(e),
                'type': 'text_processing_error',
                'stage': 'unknown'
            }
            
            # Try to identify the stage
            if 'llm' in str(e).lower() or 'bedrock' in str(e).lower():
                error_details['stage'] = 'llm'
                error_details['type'] = 'llm_error'
            elif 'tts' in str(e).lower() or 'speech' in str(e).lower():
                error_details['stage'] = 'tts'
                error_details['type'] = 'tts_error'
            
            emit('processing_error', {
                'error': str(e),
                'error_details': error_details,
                'state': 'error',
                'ready_for_input': True,
                'timestamp': int(time.time() * 1000)
            })
            
    except Exception as e:
        logger.exception(f"[{session_id}] Error handling text input: {str(e)}")
        emit('error', {'error': str(e)})

@socketio.on('ping')
def handle_ping() -> None:
    """Handle ping request for keeping WebSocket connection alive.
    
    Responds with a pong message to prevent connection timeout.
    This is particularly important for long-lived connections
    that may have periods of inactivity.
    
    Emits:
        pong: Response with current timestamp
    """
    session_id = request.sid
    timestamp = int(time.time() * 1000)
    logger.debug(f"[{session_id}] Received ping, sending pong with timestamp: {timestamp}")
    emit('pong', {'timestamp': timestamp})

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
                    new_session['conversation_history'] = old_session.get('conversation_history', [])
                    logger.info(f"[{session_id}] Restored conversation history from {previous_session_id}")
                    emit('session_restored', {
                        'status': 'restored',
                        'historyCount': len(new_session['conversation_history'])
                    })
                    return
        
        emit('session_restored', {'status': 'not_found'})
        
    except Exception as e:
        logger.error(f"Error restoring session: {str(e)}")
        emit('error', {'error': f'Session restoration failed: {str(e)}'})

# Callback functions for voice processor
def on_transcription_complete(session_id: str, transcription: str) -> None:
    """Handle completion of speech-to-text transcription.
    
    Called by VoiceProcessor when Whisper completes transcription.
    Updates session state and notifies client of the transcribed text.
    
    Args:
        session_id: Unique session identifier
        transcription: Transcribed text from audio
    
    Emits:
        transcription: The transcribed text with timestamp
        state_change: Update to 'processing_llm' state
    """
    # Update session state
    session: Optional[Dict[str, Any]] = session_manager.get_session(session_id)
    if session:
        session['processing_state'] = 'transcription_complete'
        session_manager.update_session(session_id, session)
    
    # Send transcription with state update
    socketio.emit('transcription', {
        'text': transcription,
        'timestamp': str(int(time.time() * 1000))
    }, to=session_id, namespace='/')
    
    # Send state update
    socketio.emit('state_change', {
        'state': 'processing_llm',
        'ready_for_input': False,
        'message': 'Processing with language model...'
    }, to=session_id, namespace='/')

def on_llm_response(session_id: str, response: str) -> None:
    """Handle completion of LLM response generation.
    
    Called by VoiceProcessor when Bedrock Claude completes response.
    Updates session state and sends the response text to client.
    
    Args:
        session_id: Unique session identifier
        response: Generated text response from LLM
    
    Emits:
        assistant_response: The LLM response text
        state_change: Update to 'processing_tts' state
    """
    # Update session state
    session: Optional[Dict[str, Any]] = session_manager.get_session(session_id)
    if session:
        session['processing_state'] = 'llm_complete'
        session_manager.update_session(session_id, session)
    
    # Send LLM response
    socketio.emit('assistant_response', {
        'text': response,
        'timestamp': str(int(time.time() * 1000))
    }, to=session_id, namespace='/')
    
    # Send state update
    socketio.emit('state_change', {
        'state': 'processing_tts',
        'ready_for_input': False,
        'message': 'Converting text to speech...'
    }, to=session_id, namespace='/')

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
            logger.info(f"[{session_id}] TTS stream complete - sending completion signal")
            
            # Send completion signal to client
            socketio.emit('audio_response', {
                'audio': None,  # No audio data
                'format': 'mp3',
                'chunk_size': 0,
                'timestamp': int(time.time() * 1000),
                'is_chunk': True,
                'chunk_type': 'stream_complete',  # Signal stream completion
                'stream_complete': True
            }, to=session_id)
            
            # Update session state to complete
            session = session_manager.get_session(session_id)
            if session:
                session['processing_state'] = 'complete'
                session_manager.update_session(session_id, session)
            
            # Send final state update
            socketio.emit('state_change', {
                'state': 'pending',
                'ready_for_input': True,
                'message': 'Ready for new voice input'
            }, to=session_id, namespace='/')
            
            return
        
        # Send binary audio chunk directly (continuous MP3 byte stream)
        logger.debug(f"[{session_id}] Emitting MP3 byte chunk - size: {len(audio_chunk)} bytes")
        
        # Use 'to' parameter instead of 'room' for direct emission
        socketio.emit('audio_response', {
            'audio': audio_chunk,  # Raw MP3 bytes (part of continuous stream)
            'format': 'mp3',
            'chunk_size': len(audio_chunk),
            'timestamp': int(time.time() * 1000),
            'is_chunk': True,  # Indicate this is part of continuous stream
            'chunk_type': 'mp3_bytes'  # Specify chunk type for client handling
        }, to=session_id)
        
        logger.debug(f"[{session_id}] MP3 byte chunk emitted successfully")
        
    except Exception as e:
        logger.error(f"[{session_id}] Error emitting audio: {str(e)}")
        # Try to notify client of error if still connected
        try:
            socketio.emit('processing_error', {
                'error': f'Failed to send audio: {str(e)}',
                'state': 'error',
                'ready_for_input': True,
                'timestamp': int(time.time() * 1000)
            }, to=session_id)
        except:
            pass

def on_processing_error(session_id: str, error_info: Any) -> None:
    """Handle errors in the voice processing pipeline.
    
    Called by VoiceProcessor when any step in the pipeline fails.
    Updates session state, logs the error, and notifies the client
    while ensuring the system returns to a ready state.
    
    Args:
        session_id: Unique session identifier
        error_info: Either error string or detailed error dictionary
    
    Emits:
        processing_error: Detailed error information
        state_change: Reset to 'pending' state for recovery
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
    
    # Send detailed error state to client
    socketio.emit('processing_error', {
        'error': user_message,
        'error_details': {
            'type': error_type,
            'stage': error_stage,
            'service': error_service,
            'original_message': error_message
        },
        'state': 'error',
        'ready_for_input': True,  # Client can send new input
        'timestamp': int(time.time() * 1000)
    }, to=session_id, namespace='/')
    
    # Reset session to pending state after error
    socketio.emit('state_change', {
        'state': 'pending',
        'ready_for_input': True,
        'message': 'Ready for new voice input after error'
    }, to=session_id, namespace='/')

# Register callbacks with voice processor
# These callbacks are invoked asynchronously as the voice processing
# pipeline completes each stage (STT → LLM → TTS)
voice_processor.on_transcription = on_transcription_complete
voice_processor.on_llm_response = on_llm_response
voice_processor.on_tts_audio = on_tts_audio
voice_processor.on_error = on_processing_error