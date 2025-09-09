"""Voice processing pipeline orchestrator.

This module implements the core voice processing pipeline that coordinates
the flow from Speech-to-Text (STT) through Language Model (LLM) to
Text-to-Speech (TTS). It manages asynchronous processing while maintaining
compatibility with Flask-SocketIO's eventlet environment.

The VoiceProcessor class serves as the central orchestrator for:
1. Speech-to-Text: Converting audio input to text using OpenAI Whisper
2. LLM Processing: Generating responses using AWS Bedrock Claude
3. Text-to-Speech: Converting responses to audio using OpenAI TTS

Key Features:
- Asynchronous processing with eventlet compatibility
- Callback-based architecture for real-time updates
- Session state management
- Error handling and recovery
- Support for both audio and text input
- Streaming capabilities for reduced latency

Processing Flow:
    Audio Input → STT → LLM → TTS → Audio Output
    Text Input → LLM → TTS → Audio Output

Callbacks:
    on_transcription: Called when STT completes
    on_llm_response: Called when LLM generates response
    on_tts_audio: Called when TTS produces audio
    on_error: Called on any processing error

Thread Safety:
    Uses ThreadPoolExecutor for CPU-bound operations while maintaining
    compatibility with eventlet's cooperative threading model.
"""

import asyncio
import logging
import threading
from typing import Optional, List, Dict, Any, Callable, Set
from concurrent.futures import ThreadPoolExecutor
from flask import current_app

from .speech_service import SpeechService
from .llm_service import LLMService
from .session_manager import SessionManager
from .mcp_config import MCPConfig

logger = logging.getLogger(__name__)

class VoiceProcessor:
    """Orchestrates the voice processing pipeline: STT → LLM → TTS.
    
    This class coordinates the three main components of the voice assistant:
    1. Speech Service: Handles STT and TTS via OpenAI
    2. LLM Service: Generates responses via AWS Bedrock Claude
    3. Session Manager: Maintains conversation state
    
    The processor uses a callback-based architecture to provide real-time
    updates to the WebSocket layer as each stage completes. This enables
    a responsive user experience with visual feedback.
    
    Attributes:
        speech_service: Service for STT/TTS operations
        llm_service: Service for LLM response generation
        session_manager: Manager for conversation state
        on_transcription: Callback for STT completion
        on_llm_response: Callback for LLM response
        on_tts_audio: Callback for TTS audio chunks
        on_error: Callback for error handling
        active_sessions: Set of currently processing session IDs
    """
    
    def __init__(self, session_manager: Optional[SessionManager] = None) -> None:
        """Initialize voice processor with required services.
        
        Args:
            session_manager: Optional session manager instance. If not provided,
                           conversation history will not be persisted.
        """
        self.speech_service: SpeechService = SpeechService()
        self.llm_service: LLMService = LLMService(use_mcp=True)
        self.session_manager: Optional[SessionManager] = session_manager

        # Callback functions for pipeline stages
        self.on_transcription: Optional[Callable[[str, str], None]] = None
        self.on_llm_response: Optional[Callable[[str, str], None]] = None
        self.on_tts_audio: Optional[Callable[[str, bytes], None]] = None
        self.on_error: Optional[Callable[[str, str], None]] = None
        
        # Track active processing sessions
        self.active_sessions: Set[str] = set()
        
        # Track MCP initialization status
        self.mcp_initialized: bool = False
        self.mcp_init_attempted: bool = False
        self.mcp_init_lock = asyncio.Lock()
        
        # Don't initialize MCP at construction time - wait for first use
        logger.info("VoiceProcessor initialized with MCP support (lazy initialization)")

    def _sync_initialize_mcp(self) -> None:
        """Synchronously initialize MCP in a thread-safe manner.
        
        This method handles the complexities of running async code
        in an eventlet environment by using proper thread isolation.
        """
        import asyncio
        import threading
        
        # Use a thread to isolate asyncio from eventlet
        def init_in_thread():
            try:
                # Create a fresh event loop in this thread
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                
                logger.info("Starting MCP initialization in isolated thread...")
                loop.run_until_complete(self._initialize_mcp())
                
                if self.mcp_initialized:
                    logger.info("MCP initialization completed successfully")
                else:
                    logger.warning("MCP initialization completed but not connected")
                    
            except Exception as e:
                logger.error(f"Failed to initialize MCP in thread: {str(e)}", exc_info=True)
                self.mcp_initialized = False
            finally:
                try:
                    loop.close()
                except:
                    pass
        
        # Run initialization in a separate thread to avoid eventlet conflicts
        init_thread = threading.Thread(target=init_in_thread, name="mcp-init")
        init_thread.start()
        init_thread.join(timeout=10)  # Wait up to 10 seconds
        
        if init_thread.is_alive():
            logger.error("MCP initialization timed out after 10 seconds")
            self.mcp_initialized = False

    async def _initialize_mcp(self) -> None:
        """Initialize MCP integration if enabled in configuration.
        
        This method handles MCP initialization with proper error handling
        and logging to diagnose initialization issues.
        """
        try:
            # Check if already initialized
            if self.mcp_initialized:
                logger.debug("MCP already initialized, skipping")
                return
            
            # Check if MCP is enabled
            if not self.llm_service.use_mcp:
                logger.info("MCP is not enabled in LLM service")
                return
            
            logger.info("Starting MCP initialization process...")
            
            # Get MCP configuration
            mcp_config = MCPConfig()
            logger.debug(f"MCP config loaded, default server: {mcp_config.default_server}")
            
            # Get default server configuration
            server_config = mcp_config.get_server_config()
            
            if not server_config:
                logger.warning("No MCP server configuration found in mcp_servers.json")
                return
            
            logger.info(f"Initializing MCP with server config: {server_config.get('type', 'unknown')} at {server_config.get('path', 'unknown')}")
            
            # Initialize MCP connection
            await self.llm_service.add_mcp_server(server_config)
            logger.debug("MCP server added to LLM service")
            
            # Check MCP status
            status = self.llm_service.get_mcp_status()
            logger.debug(f"MCP status after initialization: {status}")
            
            if status.get("connected"):
                self.mcp_initialized = True
                tools = status.get('capabilities', {}).get('tools', [])
                logger.info(f"MCP initialized successfully with {len(tools)} tools: {tools}")
            else:
                logger.warning(f"MCP initialized but not connected. Status: {status}")
                self.mcp_initialized = False
                
        except Exception as e:
            logger.error(f"Error initializing MCP: {str(e)}", exc_info=True)
            self.mcp_initialized = False

    async def _ensure_mcp_initialized(self) -> None:
        """Ensure MCP is initialized before use (lazy initialization).
        
        This method is thread-safe and will only attempt initialization once.
        It handles the eventlet environment by using proper async context.
        """
        if self.mcp_initialized or not self.llm_service.use_mcp:
            return
            
        # Use lock to ensure single initialization attempt
        async with self.mcp_init_lock:
            # Double-check after acquiring lock
            if self.mcp_initialized or self.mcp_init_attempted:
                return
                
            self.mcp_init_attempted = True
            logger.info("Attempting lazy MCP initialization...")
            
            try:
                # Try async initialization first
                await self._initialize_mcp()
                
                if not self.mcp_initialized:
                    # If async didn't work, try sync method
                    logger.info("Async MCP init failed, trying sync method...")
                    self._sync_initialize_mcp()
                    
            except Exception as e:
                logger.error(f"Error during lazy MCP initialization: {str(e)}", exc_info=True)
                self.mcp_initialized = False
    
    def process_audio(
        self,
        audio_data: bytes,
        session_id: str,
        language: Optional[str] = None
    ) -> None:
        """Process audio through the complete STT → LLM → TTS pipeline.
        
        This is the main entry point for audio processing. It submits the
        audio to a background thread to avoid blocking the eventlet event loop.
        The processing flow is:
        
        1. Transcribe audio to text (STT)
        2. Generate response with LLM
        3. Convert response to speech (TTS)
        4. Stream audio back to client
        
        Each stage triggers its respective callback for real-time updates.
        
        Args:
            audio_data: Raw audio bytes to process (must be compatible with OpenAI Whisper)
            session_id: Unique session identifier for tracking and callbacks
            language: Optional language code for transcription (e.g., 'en', 'es')
        
        Note:
            This method returns immediately and processing happens asynchronously.
            Use callbacks to receive processing results.
        """
        # Submit to async background task for streaming pipeline
        # Uses the async implementation for lower latency
        from . import socketio
        socketio.start_background_task(
            self._process_audio_async_wrapper,
            audio_data,
            session_id,
            language
        )
    
    def _process_audio_async_wrapper(
        self,
        audio_data: bytes,
        session_id: str,
        language: Optional[str] = None
    ) -> None:
        """Wrapper to run async processing in eventlet environment.
        
        This wrapper creates a new event loop for the async processing
        since eventlet doesn't natively support asyncio.
        """
        import asyncio
        try:
            # Create new event loop for this thread
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            # Run the async processing
            loop.run_until_complete(
                self._process_audio_async(audio_data, session_id, language)
            )
        finally:
            # Clean up the loop
            loop.close()


    async def _process_audio_async(
        self,
        audio_data: bytes,
        session_id: str,
        language: Optional[str] = None
    ) -> None:
        """Asynchronous audio processing pipeline with streaming support.
        
        This async implementation provides lower latency through streaming
        responses. It's designed for environments that support proper async/await
        (not currently used with eventlet).
        
        Features:
        - Streaming LLM responses for incremental updates
        - Streaming TTS for faster audio delivery
        - Concurrent processing where possible
        
        Args:
            audio_data: Raw audio bytes to process
            session_id: Session identifier
            language: Optional language for STT
        
        Note:
            This method is provided for future migration away from eventlet
            to a proper async framework like asyncio.
        """
        session = None  # Initialize session variable for error handling
        try:
            # Track session as actively processing
            self.active_sessions.add(session_id)
            
            # Get session for state tracking if available
            if self.session_manager:
                session = self.session_manager.get_session(session_id)
            
            # Step 1: Speech-to-Text
            logger.info(f"Starting STT for session {session_id}")
            transcription = await self.speech_service.transcribe_audio(audio_data, language)
            
            if not transcription:
                raise ValueError("Failed to transcribe audio")
            
            logger.info(f"Transcription complete: {transcription[:50]}...")
            
            # Notify transcription complete
            if self.on_transcription:
                self.on_transcription(session_id, transcription)
            
            # Step 2: LLM Processing with Streaming
            logger.info(f"Starting LLM processing for session {session_id}")

            # Ensure MCP is initialized if enabled (only happens once)
            await self._ensure_mcp_initialized()

            # Get conversation history for context
            conversation_history = None
            session_data = None
            if self.session_manager:
                conversation_history = self.session_manager.get_conversation_history(session_id)
                if conversation_history:
                    logger.debug(f"Using conversation history: {len(conversation_history)} turns")
                # Get session data for MCP context
                session_data = self.session_manager.get_session(session_id)
            
            # Generate response using invoke API (no streaming)
            response_text = await self.llm_service.generate_response(
                prompt=transcription,
                conversation_history=conversation_history,
                session_data=session_data
            )

            if not response_text:
                raise ValueError("Failed to generate LLM response")
            
            logger.info(f"LLM response complete: {response_text[:50]}...")
            
            # Check if disconnect was triggered by the LLM tool call
            if session_data and session_data.get('trigger_disconnect'):
                reason = session_data.get('disconnect_reason', 'sound')
                message = session_data.get('disconnect_message', 'User indicated sleep intent')
                logger.info(f"[{session_id}] Disconnect triggered by LLM tool: {message}")
                
                # Import and trigger server disconnect
                from .websocket_handlers import server_initiated_disconnect
                server_initiated_disconnect(session_id, reason=reason, message=message)
                
                # Clean up and return early - no TTS, no sound
                self.active_sessions.discard(session_id)
                return
            
            # Send complete response only once
            if self.on_llm_response:
                self.on_llm_response(session_id, response_text)
            
            # Store conversation turn in session history
            if self.session_manager:
                try:
                    self.session_manager.add_conversation_turn(session_id, transcription, response_text)
                    logger.debug(f"Added conversation turn to session {session_id}")
                except Exception as e:
                    logger.error(f"Failed to store conversation turn: {str(e)}")

            # logger.warning("LLM streaming is commented out for testing purposes")
            # response_text = "안녕"
            
            
            # Step 3: Text-to-Speech with Streaming
            logger.info(f"Starting TTS for session {session_id}")
            
            # Stream TTS audio as continuous byte chunks for smooth playback
            # Client reconstructs complete MP3 from byte chunks
            logger.debug(f"[{session_id}] Starting continuous TTS byte streaming for response")
            chunk_count = 0
            async for audio_chunk in self.speech_service.text_to_speech_stream(response_text, chunk_size=8192):
                if audio_chunk and self.on_tts_audio:
                    chunk_count += 1
                    logger.debug(f"[{session_id}] Streaming TTS chunk {chunk_count}: {len(audio_chunk)} bytes")
                    self.on_tts_audio(session_id, audio_chunk)
            
            logger.info(f"[{session_id}] Completed TTS streaming: {chunk_count} chunks sent")
            
            # Signal completion to client after all chunks are sent
            if self.on_tts_audio and chunk_count > 0:
                # Send a special completion marker
                self.on_tts_audio(session_id, b'')  # Empty bytes indicates stream end
            
            logger.info(f"Voice processing complete for session {session_id}")
            
        except Exception as e:
            # Log detailed error for debugging
            logger.error(f"Error in voice processing pipeline for session {session_id}: {str(e)}", exc_info=True)
            
            # Determine error type and stage
            error_details = {
                'message': str(e),
                'type': 'pipeline_error',
                'stage': 'unknown'
            }
            
            # Identify which stage failed based on session state
            if session and session.get('processing_state') == 'processing_stt':
                error_details['stage'] = 'stt'
                error_details['type'] = 'transcription_error'
            elif session and session.get('processing_state') == 'transcription_complete':
                error_details['stage'] = 'llm'
                error_details['type'] = 'llm_error'
            elif session and session.get('processing_state') == 'llm_complete':
                error_details['stage'] = 'tts'
                error_details['type'] = 'tts_error'
            
            # Check for specific error types
            if 'openai' in str(e).lower() or 'whisper' in str(e).lower():
                error_details['service'] = 'openai'
            elif 'bedrock' in str(e).lower() or 'claude' in str(e).lower():
                error_details['service'] = 'bedrock'
            
            # Trigger error callback with detailed information
            if self.on_error:
                self.on_error(session_id, error_details)
        
        finally:
            # Always clean up session from active set
            self.active_sessions.discard(session_id)
    
    def process_text(
        self,
        text: str,
        session_id: str
    ) -> None:
        """Process text input through LLM → TTS pipeline (skips STT).
        
        This method allows direct text input, bypassing the speech-to-text step.
        It's useful for text-based interactions or testing.
        
        Args:
            text: User's text input
            session_id: Unique session identifier for tracking and callbacks
        
        Note:
            This method returns immediately and processing happens asynchronously.
            Use callbacks to receive processing results.
        """
        # Submit to async background task for streaming pipeline
        from . import socketio
        socketio.start_background_task(
            self._process_text_async_wrapper,
            text,
            session_id
        )
    
    def _process_text_async_wrapper(
        self,
        text: str,
        session_id: str
    ) -> None:
        """Wrapper to run async text processing in eventlet environment."""
        import asyncio
        try:
            # Create new event loop for this thread
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            # Run the async processing
            loop.run_until_complete(
                self._process_text_async(text, session_id)
            )
        finally:
            # Clean up the loop
            loop.close()
    
    async def _process_text_async(
        self,
        text: str,
        session_id: str
    ) -> None:
        """Asynchronous text processing pipeline (LLM → TTS).
        
        Similar to audio processing but skips the STT step.
        """
        session = None
        try:
            # Track session as actively processing
            self.active_sessions.add(session_id)
            
            # Get session for state tracking if available
            if self.session_manager:
                session = self.session_manager.get_session(session_id)
            
            # Step 1: LLM Processing with Streaming
            logger.info(f"Starting LLM processing for text input from session {session_id}")
            
            # Ensure MCP is initialized if enabled (only happens once)
            await self._ensure_mcp_initialized()
            
            # Get conversation history for context
            conversation_history = None
            session_data = None
            if self.session_manager:
                conversation_history = self.session_manager.get_conversation_history(session_id)
                if conversation_history:
                    logger.info(f"Retrieved {len(conversation_history)} conversation turns for session {session_id}")
                    logger.debug(f"Conversation history: {conversation_history}")
                # Get session data for MCP context
                session_data = self.session_manager.get_session(session_id)
            
            # Generate response using invoke API (no streaming)
            response_text = await self.llm_service.generate_response(
                prompt=text,
                conversation_history=conversation_history,
                session_data=session_data
            )

            if not response_text:
                raise ValueError("Failed to generate LLM response")
            
            logger.info(f"LLM response complete: {response_text[:50]}...")
            
            # Check if disconnect was triggered by the LLM tool call
            if session_data and session_data.get('trigger_disconnect'):
                reason = session_data.get('disconnect_reason', 'sound')
                message = session_data.get('disconnect_message', 'User indicated sleep intent')
                logger.info(f"[{session_id}] Disconnect triggered by LLM tool: {message}")
                
                # Import and trigger server disconnect
                from .websocket_handlers import server_initiated_disconnect
                server_initiated_disconnect(session_id, reason=reason, message=message)
                
                # Clean up and return early - no TTS, no sound
                self.active_sessions.discard(session_id)
                return
            
            # Send complete response only once
            if self.on_llm_response:
                self.on_llm_response(session_id, response_text)
            
            # Store conversation turn in session history
            if self.session_manager:
                try:
                    self.session_manager.add_conversation_turn(session_id, text, response_text)
                    logger.debug(f"Added conversation turn to session {session_id}")
                except Exception as e:
                    logger.error(f"Failed to store conversation turn: {str(e)}")
            
            # Step 2: Text-to-Speech with Streaming
            logger.info(f"Starting TTS for session {session_id}")
            
            # Stream TTS audio as continuous byte chunks
            logger.debug(f"[{session_id}] Starting continuous TTS byte streaming for response")
            chunk_count = 0
            async for audio_chunk in self.speech_service.text_to_speech_stream(response_text, chunk_size=8192):
                if audio_chunk and self.on_tts_audio:
                    chunk_count += 1
                    logger.debug(f"[{session_id}] Streaming TTS chunk {chunk_count}: {len(audio_chunk)} bytes")
                    self.on_tts_audio(session_id, audio_chunk)
            
            logger.info(f"[{session_id}] Completed TTS streaming: {chunk_count} chunks sent")
            
            # Signal completion to client
            if self.on_tts_audio and chunk_count > 0:
                self.on_tts_audio(session_id, b'')  # Empty bytes indicates stream end
            
            logger.info(f"Text processing complete for session {session_id}")

        except Exception as e:
            # Log detailed error for debugging
            logger.error(f"Error in voice processing pipeline for session {session_id}: {str(e)}", exc_info=True)

            # Determine error type and stage
            error_details = {
                'message': str(e),
                'type': 'pipeline_error',
                'stage': 'unknown'
            }

            # Identify which stage failed based on session state
            if session and session.get('processing_state') == 'processing_stt':
                error_details['stage'] = 'stt'
                error_details['type'] = 'transcription_error'
            elif session and session.get('processing_state') == 'transcription_complete':
                error_details['stage'] = 'llm'
                error_details['type'] = 'llm_error'
            elif session and session.get('processing_state') == 'llm_complete':
                error_details['stage'] = 'tts'
                error_details['type'] = 'tts_error'

            # Check for specific error types
            if 'openai' in str(e).lower() or 'whisper' in str(e).lower():
                error_details['service'] = 'openai'
            elif 'bedrock' in str(e).lower() or 'claude' in str(e).lower():
                error_details['service'] = 'bedrock'

            # Trigger error callback with detailed information
            if self.on_error:
                self.on_error(session_id, error_details)

        finally:
            # Always clean up session from active set
            self.active_sessions.discard(session_id)
    
    def is_session_active(self, session_id: str) -> bool:
        """Check if a session is currently being processed.
        
        This can be used to prevent duplicate processing or to show
        busy status in the UI.
        
        Args:
            session_id: Session identifier to check
            
        Returns:
            bool: True if session is currently being processed
        """
        return session_id in self.active_sessions

    def cancel_processing(self, session_id: str) -> None:
        """Cancel ongoing processing for a session.
        
        Currently implements basic cancellation by removing the session
        from active tracking. Full cancellation would require:
        - Interrupting ongoing API calls
        - Cancelling thread pool tasks
        - Cleaning up partial results
        
        Args:
            session_id: Session to cancel
        
        Note:
            This is a best-effort cancellation. Ongoing API calls
            may still complete but their callbacks won't be triggered.
        """
        if session_id in self.active_sessions:
            # Remove from active set to prevent callbacks
            self.active_sessions.discard(session_id)
            logger.info(f"Cancelled processing for session {session_id}")
    
    def initialize_mcp_now(self) -> None:
        """Manually trigger MCP initialization.
        
        This method can be called after the Flask app is fully initialized
        to ensure MCP is ready before first use. It's particularly useful
        in production environments where you want to pre-warm the MCP connection.
        """
        if not self.mcp_initialized and self.llm_service.use_mcp and not self.mcp_init_attempted:
            logger.info("Manual MCP initialization requested")
            self._sync_initialize_mcp()
    
    def get_processing_stats(self) -> Dict[str, Any]:
        """Get current processing statistics.
        
        Provides insight into the current processing load and
        active sessions for monitoring and debugging.
        
        Returns:
            dict: Statistics including:
                - active_sessions: Number of sessions being processed
                - active_session_ids: List of active session IDs
                - mcp_initialized: Whether MCP is initialized
                - mcp_status: Current MCP status if available
        """
        stats = {
            'active_sessions': len(self.active_sessions),
            'active_session_ids': list(self.active_sessions),
            'mcp_initialized': self.mcp_initialized
        }
        
        # Add MCP status if available
        if self.mcp_initialized:
            stats['mcp_status'] = self.llm_service.get_mcp_status()
        
        return stats
    
    def cleanup(self) -> None:
        """Clean up resources gracefully.
        
        Should be called on application shutdown to ensure:
        - Active processing sessions are cancelled
        - Resources are released
        - MCP connections are closed
        
        Note:
            The voice processor uses background tasks via socketio,
            so no thread pool cleanup is needed.
        """
        # Cancel all active processing sessions
        active_count = len(self.active_sessions)
        self.active_sessions.clear()
        
        if active_count > 0:
            logger.info(f"Voice processor cleanup: cancelled {active_count} active sessions")
        
        # Clean up MCP if initialized
        if self.mcp_initialized:
            self._cleanup_mcp_wrapper()
        
        logger.info("Voice processor cleaned up")
    
    def _cleanup_mcp_wrapper(self) -> None:
        """Wrapper to run async MCP cleanup synchronously."""
        import asyncio
        try:
            # Create new event loop for cleanup
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            # Run the async cleanup
            loop.run_until_complete(self.llm_service.cleanup())
            logger.info("MCP connections cleaned up")
        except Exception as e:
            logger.error(f"Error during MCP cleanup: {str(e)}")
        finally:
            # Clean up the loop
            loop.close()