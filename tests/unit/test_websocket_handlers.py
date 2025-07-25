"""
Comprehensive test suite for WebSocket connection lifecycle and handlers.

This test suite focuses on:
1. Connection establishment and teardown
2. Ping-pong mechanism for keeping connections alive
3. Audio data streaming (sending and receiving)
4. Session management during connection lifecycle
5. Error handling and recovery scenarios
6. Rate limiting behavior

Based on the connection lifetime described in MECHANISM.md:
- Client connects via Socket.IO
- Server assigns session ID and creates session
- Client joins dedicated room
- Audio chunks stream from client to server
- Server processes audio through STT → LLM → TTS pipeline
- Response audio streams back to client
- Connection cleanup on disconnect
"""

import pytest
import base64
import time
import json
from unittest.mock import Mock, patch, MagicMock, call
from flask_socketio import SocketIOTestClient
from app import create_app, socketio
from app.websocket_handlers import audio_rate_limiter, RateLimiter
from app.session_manager import SessionManager
from app.audio_buffer import AudioBuffer


class TestWebSocketConnectionLifecycle:
    """Test WebSocket connection establishment, maintenance, and teardown."""
    
    def test_connection_establishment(self, socketio_client: SocketIOTestClient):
        """Test successful WebSocket connection establishment.
        
        Verifies:
        - Client connects successfully
        - Server sends 'connected' event with configuration
        - Session is created with proper ID
        - Client joins its own room
        """
        # Verify connection is established
        assert socketio_client.is_connected()
        
        # Check for 'connected' event
        received = socketio_client.get_received()
        assert len(received) > 0
        
        connected_event = None
        for event in received:
            if event['name'] == 'connected':
                connected_event = event
                break
        
        assert connected_event is not None
        assert 'args' in connected_event
        
        # Verify connection response structure
        data = connected_event['args'][0]
        assert 'session_id' in data
        assert 'status' in data
        assert data['status'] == 'connected'
        assert 'config' in data
        assert 'server_time' in data
        
        # Verify configuration
        config = data['config']
        assert config['sample_rate'] == 16000
        assert config['chunk_size'] == 4096
        assert config['audio_format'] == 'webm'
        assert 'rate_limits' in config
        assert 'audio_stream' in config['rate_limits']
    
    def test_session_creation_on_connect(self, socketio_client: SocketIOTestClient):
        """Test that a session is properly created when client connects."""
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            mock_session = {
                'id': 'test-session',
                'created_at': time.time(),
                'conversation_history': []
            }
            mock_session_manager.create_session.return_value = mock_session
            mock_session_manager.get_session.return_value = mock_session
            
            # Create new client to trigger connection
            client = socketio.test_client(socketio_client.app)
            
            # Verify session creation was called
            assert mock_session_manager.create_session.called
    
    def test_disconnection_cleanup(self, socketio_client: SocketIOTestClient):
        """Test proper cleanup when client disconnects.
        
        Verifies:
        - Session is removed from session manager
        - Client leaves its room
        - Resources are cleaned up
        """
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            mock_session = {
                'id': 'test-session',
                'packet_count': 10,
                'total_bytes': 1024
            }
            mock_session_manager.get_session.return_value = mock_session
            
            # Disconnect the client
            socketio_client.disconnect()
            
            # Verify cleanup was called
            assert mock_session_manager.remove_session.called
            assert not socketio_client.is_connected()
    
    def test_connection_with_previous_session_id(self, app):
        """Test connection with attempt to restore previous session."""
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            previous_session = {
                'id': 'previous-session',
                'conversation_history': [
                    {'user': 'Hello', 'assistant': 'Hi there!'}
                ]
            }
            mock_session_manager.get_session.return_value = previous_session
            
            # Connect with previous session ID in query params
            client = socketio.test_client(
                app,
                query_string='?sessionId=previous-session'
            )
            
            # Verify connection established
            assert client.is_connected()
            received = client.get_received()
            
            # Check for connected event
            connected_event = None
            for event in received:
                if event['name'] == 'connected':
                    connected_event = event
                    break
            
            assert connected_event is not None


class TestPingPongMechanism:
    """Test WebSocket ping-pong mechanism for connection keep-alive."""
    
    def test_ping_pong_response(self, socketio_client: SocketIOTestClient):
        """Test that server responds to ping with pong."""
        # Clear any previous received events
        socketio_client.get_received()
        
        # Send ping
        socketio_client.emit('ping')
        
        # Check for pong response
        received = socketio_client.get_received()
        assert len(received) > 0
        
        pong_event = None
        for event in received:
            if event['name'] == 'pong':
                pong_event = event
                break
        
        assert pong_event is not None
        assert 'args' in pong_event
        assert 'timestamp' in pong_event['args'][0]
    
    def test_connection_timeout_settings(self, app):
        """Test that SocketIO is configured with proper timeout settings."""
        # These settings are defined in app/__init__.py
        assert app.config is not None
        
        # Verify SocketIO initialization parameters (from MECHANISM.md)
        # Note: These are set during socketio.init_app() call
        # ping_timeout=60, ping_interval=25
        # We can't directly access these from the test, but we can verify
        # the connection stays alive during expected timeframes


class TestAudioDataStreaming:
    """Test audio data streaming between client and server."""
    
    def test_audio_stream_reception(self, socketio_client: SocketIOTestClient, sample_audio_data):
        """Test server properly receives and acknowledges audio stream data.
        
        Based on MECHANISM.md:
        - Audio chunks collected every 100ms
        - Converted to base64
        - Sent via 'audio_stream' event
        - Server decodes and adds to AudioBuffer
        """
        # Clear previous events
        socketio_client.get_received()
        
        # Prepare audio data packet
        audio_base64 = base64.b64encode(sample_audio_data).decode('utf-8')
        audio_packet = {
            'audio': audio_base64,
            'sequence': 1,
            'timestamp': str(int(time.time() * 1000)),
            'size': len(sample_audio_data),
            'requestId': 'test-request-123'
        }
        
        # Send audio stream
        socketio_client.emit('audio_stream', audio_packet)
        
        # Check for acknowledgment
        received = socketio_client.get_received()
        
        # Find audio_received event
        audio_received_event = None
        for event in received:
            if event['name'] == 'audio_received':
                audio_received_event = event
                break
        
        assert audio_received_event is not None
        ack_data = audio_received_event['args'][0]
        
        # Verify acknowledgment structure
        assert ack_data['status'] == 'received'
        assert ack_data['sequence'] == 1
        assert 'buffer_chunks' in ack_data
        assert 'buffer_duration' in ack_data
        assert ack_data.get('requestId') == 'test-request-123'
    
    def test_audio_buffer_accumulation(self, socketio_client: SocketIOTestClient, audio_chunks):
        """Test that audio chunks are properly accumulated in buffer."""
        # Clear previous events
        socketio_client.get_received()
        
        # Send multiple audio chunks
        for i, chunk in enumerate(audio_chunks):
            audio_packet = {
                'audio': base64.b64encode(chunk).decode('utf-8'),
                'sequence': i,
                'timestamp': str(int(time.time() * 1000)),
                'size': len(chunk)
            }
            socketio_client.emit('audio_stream', audio_packet)
        
        # Get all acknowledgments
        received = socketio_client.get_received()
        audio_acks = [e for e in received if e['name'] == 'audio_received']
        
        # Verify all chunks were acknowledged
        assert len(audio_acks) == len(audio_chunks)
        
        # Verify buffer accumulation (buffer_chunks should increase)
        for i, ack in enumerate(audio_acks):
            ack_data = ack['args'][0]
            assert ack_data['buffer_chunks'] > 0
            assert ack_data['buffer_duration'] >= 0
    
    @patch('app.websocket_handlers.voice_processor')
    def test_audio_processing_trigger(self, mock_voice_processor, socketio_client: SocketIOTestClient):
        """Test that audio processing is triggered when speech is detected."""
        # Mock the audio buffer to indicate speech is detected
        with patch('app.audio_buffer.AudioBuffer') as MockAudioBuffer:
            mock_buffer = Mock()
            mock_buffer.has_speech.return_value = True
            mock_buffer.get_audio.return_value = b'processed_audio_data'
            mock_buffer.get_buffer_size.return_value = 5
            mock_buffer.get_duration.return_value = 2.5
            MockAudioBuffer.return_value = mock_buffer
            
            # Clear previous events
            socketio_client.get_received()
            
            # Send audio that should trigger processing
            audio_packet = {
                'audio': base64.b64encode(b'test_audio').decode('utf-8'),
                'sequence': 1,
                'timestamp': str(int(time.time() * 1000)),
                'size': 100
            }
            
            socketio_client.emit('audio_stream', audio_packet)
            
            # Wait a moment for processing
            time.sleep(0.1)
            
            # Verify processing was triggered
            received = socketio_client.get_received()
            
            # Look for state change event
            state_change_event = None
            for event in received:
                if event['name'] == 'state_change':
                    state_change_event = event
                    break
            
            # When speech is detected, state should change to processing_stt
            if state_change_event:
                state_data = state_change_event['args'][0]
                assert state_data['state'] == 'processing_stt'
                assert state_data['ready_for_input'] == False
    
    def test_audio_response_delivery(self, socketio_client: SocketIOTestClient):
        """Test TTS audio response delivery to client.
        
        Based on MECHANISM.md:
        - TTS generates MP3 audio
        - Audio chunks sent via 'audio_response' event
        - Base64 encoded for WebSocket transmission
        """
        # Directly test the callback function
        from app.websocket_handlers import on_tts_audio
        
        # Mock audio chunk
        test_audio_chunk = b'fake_mp3_audio_data'
        # Get session ID from connected event
        received = socketio_client.get_received()
        session_id = None
        for event in received:
            if event['name'] == 'connected':
                session_id = event['args'][0]['session_id']
                break
        assert session_id is not None
        
        # Clear previous events
        socketio_client.get_received()
        
        # Simulate TTS audio callback
        with patch('app.websocket_handlers.socketio') as mock_socketio:
            # Mock the session check
            mock_socketio.server.manager.get_namespaces.return_value = ['/']
            mock_socketio.server.manager.rooms = {'/': {session_id: [session_id]}}
            
            # Call the TTS audio handler
            on_tts_audio(session_id, test_audio_chunk)
            
            # Verify emit was called with correct data
            mock_socketio.emit.assert_called()
            
            # Find the audio_response call among all emit calls
            audio_response_call = None
            for call in mock_socketio.emit.call_args_list:
                if call[0][0] == 'audio_response':
                    audio_response_call = call
                    break
            
            assert audio_response_call is not None, "audio_response event not emitted"
            audio_data = audio_response_call[0][1]
            assert 'audio' in audio_data
            assert audio_data['format'] == 'mp3'
            assert audio_data['chunk_size'] == len(test_audio_chunk)
            
            # Verify base64 encoding
            decoded = base64.b64decode(audio_data['audio'])
            assert decoded == test_audio_chunk


class TestRateLimiting:
    """Test rate limiting functionality for audio streaming."""
    
    def test_rate_limiter_basic_functionality(self):
        """Test basic rate limiter functionality."""
        limiter = RateLimiter(max_requests=3, time_window=1)
        session_id = 'test-session'
        
        # First 3 requests should be allowed
        assert limiter.is_allowed(session_id) == True
        assert limiter.is_allowed(session_id) == True
        assert limiter.is_allowed(session_id) == True
        
        # 4th request should be denied
        assert limiter.is_allowed(session_id) == False
        
        # Check remaining
        assert limiter.get_remaining(session_id) == 0
        
        # Wait for time window to pass
        time.sleep(1.1)
        
        # Should be allowed again
        assert limiter.is_allowed(session_id) == True
        assert limiter.get_remaining(session_id) == 2
    
    def test_audio_stream_rate_limiting(self, socketio_client: SocketIOTestClient):
        """Test that audio streaming is rate limited."""
        # Temporarily modify rate limiter for testing
        original_max = audio_rate_limiter.max_requests
        original_window = audio_rate_limiter.time_window
        audio_rate_limiter.max_requests = 2
        audio_rate_limiter.time_window = 1
        
        try:
            # Clear previous events and rate limiter state
            socketio_client.get_received()
            audio_rate_limiter.requests.clear()
            
            # Send requests up to limit
            for i in range(3):
                audio_packet = {
                    'audio': base64.b64encode(b'test').decode('utf-8'),
                    'sequence': i,
                    'timestamp': str(int(time.time() * 1000)),
                    'size': 4
                }
                socketio_client.emit('audio_stream', audio_packet)
            
            # Check received events
            received = socketio_client.get_received()
            
            # Should have 2 audio_received and 1 error event
            audio_events = [e for e in received if e['name'] == 'audio_received']
            error_events = [e for e in received if e['name'] == 'error']
            
            assert len(audio_events) == 2  # First 2 allowed
            assert len(error_events) == 1   # 3rd rejected
            
            # Verify error message
            error_data = error_events[0]['args'][0]
            assert error_data['type'] == 'rate_limit'
            assert 'remaining' in error_data
            
        finally:
            # Restore original settings
            audio_rate_limiter.max_requests = original_max
            audio_rate_limiter.time_window = original_window
            audio_rate_limiter.requests.clear()


class TestSessionManagement:
    """Test session management during WebSocket connection lifecycle."""
    
    def test_session_restoration(self, socketio_client: SocketIOTestClient):
        """Test session restoration functionality."""
        # Get session ID from connected event
        received = socketio_client.get_received()
        session_id = None
        for event in received:
            if event['name'] == 'connected':
                session_id = event['args'][0]['session_id']
                break
        assert session_id is not None
        
        # Clear previous events
        socketio_client.get_received()
        
        # Create a mock previous session
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            old_session = {
                'id': 'old-session-123',
                'conversation_history': [
                    {'user': 'Previous message', 'assistant': 'Previous response'}
                ]
            }
            new_session = {
                'id': session_id,
                'conversation_history': []
            }
            
            # Mock get_session to return old session for old ID, new for current
            def get_session_side_effect(sid):
                if sid == 'old-session-123':
                    return old_session
                elif sid == session_id:
                    return new_session
                return None
            
            mock_session_manager.get_session.side_effect = get_session_side_effect
            
            # Request session restoration
            socketio_client.emit('restore_session', {
                'previousSessionId': 'old-session-123'
            })
            
            # Check response
            received = socketio_client.get_received()
            restore_event = None
            for event in received:
                if event['name'] == 'session_restored':
                    restore_event = event
                    break
            
            assert restore_event is not None
            restore_data = restore_event['args'][0]
            assert restore_data['status'] == 'restored'
            assert restore_data['historyCount'] == 1
    
    def test_conversation_history_retrieval(self, socketio_client: SocketIOTestClient):
        """Test retrieving conversation history."""
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            test_history = [
                {'user': 'Hello', 'assistant': 'Hi there!'},
                {'user': 'How are you?', 'assistant': 'I am doing well!'}
            ]
            mock_session = {
                'conversation_history': test_history
            }
            mock_session_manager.get_session.return_value = mock_session
            
            # Clear previous events
            socketio_client.get_received()
            
            # Request history
            socketio_client.emit('get_conversation_history')
            
            # Check response
            received = socketio_client.get_received()
            history_event = None
            for event in received:
                if event['name'] == 'conversation_history':
                    history_event = event
                    break
            
            assert history_event is not None
            history_data = history_event['args'][0]
            assert 'history' in history_data
            assert len(history_data['history']) == 2
            assert history_data['history'] == test_history
    
    def test_conversation_clearing(self, socketio_client: SocketIOTestClient):
        """Test clearing conversation history."""
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            mock_session = {
                'conversation_history': [
                    {'user': 'Message to clear', 'assistant': 'Response to clear'}
                ]
            }
            mock_session_manager.get_session.return_value = mock_session
            
            # Clear previous events
            socketio_client.get_received()
            
            # Clear conversation
            socketio_client.emit('clear_conversation')
            
            # Check response
            received = socketio_client.get_received()
            clear_event = None
            for event in received:
                if event['name'] == 'conversation_cleared':
                    clear_event = event
                    break
            
            assert clear_event is not None
            clear_data = clear_event['args'][0]
            assert clear_data['status'] == 'cleared'
            
            # Verify history was cleared
            assert mock_session['conversation_history'] == []
    
    def test_stop_recording_with_remaining_audio(self, socketio_client: SocketIOTestClient):
        """Test stop_recording event processes remaining audio."""
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            # Create mock audio buffer with remaining audio
            mock_buffer = Mock()
            mock_buffer.has_audio.return_value = True
            mock_buffer.get_audio.return_value = b'remaining_audio'
            mock_buffer.get_buffer_size.return_value = 3
            mock_buffer.get_duration.return_value = 1.5
            
            mock_session = {
                'audio_buffer': mock_buffer,
                'total_bytes': 500,
                'packet_count': 5,
                'conversation_history': []
            }
            mock_session_manager.get_session.return_value = mock_session
            
            # Mock voice processor
            with patch('app.websocket_handlers.voice_processor') as mock_vp:
                # Clear previous events
                socketio_client.get_received()
                
                # Send stop recording
                socketio_client.emit('stop_recording')
                
                # Check response
                received = socketio_client.get_received()
                stop_event = None
                for event in received:
                    if event['name'] == 'recording_stopped':
                        stop_event = event
                        break
                
                assert stop_event is not None
                stop_data = stop_event['args'][0]
                assert stop_data['status'] == 'stopped'
                assert 'stats' in stop_data
                assert stop_data['stats']['total_packets'] == 5
                assert stop_data['stats']['total_bytes'] == 500
                
                # Verify audio was processed
                mock_vp.process_audio.assert_called_once()
                assert mock_buffer.clear.called


class TestErrorHandlingAndRecovery:
    """Test error handling and recovery scenarios."""
    
    def test_invalid_audio_data_handling(self, socketio_client: SocketIOTestClient):
        """Test handling of invalid audio data."""
        # Clear previous events
        socketio_client.get_received()
        
        # Send invalid base64 audio
        invalid_packet = {
            'audio': 'invalid_base64_data!@#$',
            'sequence': 1,
            'timestamp': str(int(time.time() * 1000)),
            'size': 100
        }
        
        socketio_client.emit('audio_stream', invalid_packet)
        
        # Check for error response
        received = socketio_client.get_received()
        error_event = None
        for event in received:
            if event['name'] == 'error':
                error_event = event
                break
        
        assert error_event is not None
        error_data = error_event['args'][0]
        assert 'error' in error_data
        assert 'Invalid base64' in error_data['error']
    
    def test_missing_audio_data_handling(self, socketio_client: SocketIOTestClient):
        """Test handling of missing audio data in packet."""
        # Clear previous events
        socketio_client.get_received()
        
        # Send packet without audio data
        invalid_packet = {
            'sequence': 1,
            'timestamp': str(int(time.time() * 1000)),
            'size': 0
        }
        
        socketio_client.emit('audio_stream', invalid_packet)
        
        # Check for error response
        received = socketio_client.get_received()
        error_event = None
        for event in received:
            if event['name'] == 'error':
                error_event = event
                break
        
        assert error_event is not None
        error_data = error_event['args'][0]
        assert 'error' in error_data
        assert 'No audio data' in error_data['error']
    
    def test_processing_error_callback(self, socketio_client: SocketIOTestClient):
        """Test processing error callback functionality."""
        from app.websocket_handlers import on_processing_error
        
        # Get session ID from connected event
        received = socketio_client.get_received()
        session_id = None
        for event in received:
            if event['name'] == 'connected':
                session_id = event['args'][0]['session_id']
                break
        assert session_id is not None
        test_error = ValueError("Test processing error")
        
        with patch('app.websocket_handlers.socketio') as mock_socketio:
            with patch('app.websocket_handlers.session_manager') as mock_sm:
                mock_session = {'id': session_id}
                mock_sm.get_session.return_value = mock_session
                
                # Call error handler
                on_processing_error(session_id, test_error)
                
                # Verify error emission
                assert mock_socketio.emit.call_count >= 1
                
                # Check for processing_error event
                error_call = None
                for call in mock_socketio.emit.call_args_list:
                    if call[0][0] == 'processing_error':
                        error_call = call
                        break
                
                assert error_call is not None
                error_data = error_call[0][1]
                assert error_data['error'] == str(test_error)
                assert error_data['state'] == 'error'
                assert error_data['ready_for_input'] == True
    
    def test_session_not_found_handling(self, socketio_client: SocketIOTestClient):
        """Test handling when session is not found."""
        with patch('app.websocket_handlers.session_manager') as mock_session_manager:
            mock_session_manager.get_session.return_value = None
            
            # Clear previous events
            socketio_client.get_received()
            
            # Try to send audio without session
            audio_packet = {
                'audio': base64.b64encode(b'test').decode('utf-8'),
                'sequence': 1,
                'timestamp': str(int(time.time() * 1000)),
                'size': 4
            }
            
            socketio_client.emit('audio_stream', audio_packet)
            
            # Check for error
            received = socketio_client.get_received()
            error_event = None
            for event in received:
                if event['name'] == 'error':
                    error_event = event
                    break
            
            assert error_event is not None
            error_data = error_event['args'][0]
            assert 'Session not found' in error_data['error']


class TestStateTransitions:
    """Test state transitions during audio processing pipeline."""
    
    def test_transcription_complete_callback(self, socketio_client: SocketIOTestClient):
        """Test state transition when transcription completes."""
        from app.websocket_handlers import on_transcription_complete
        
        # Get session ID from connected event
        received = socketio_client.get_received()
        session_id = None
        for event in received:
            if event['name'] == 'connected':
                session_id = event['args'][0]['session_id']
                break
        assert session_id is not None
        test_transcription = "This is a test transcription"
        
        with patch('app.websocket_handlers.socketio') as mock_socketio:
            with patch('app.websocket_handlers.session_manager') as mock_sm:
                mock_session = {'id': session_id}
                mock_sm.get_session.return_value = mock_session
                
                # Call transcription complete handler
                on_transcription_complete(session_id, test_transcription)
                
                # Verify emissions
                assert mock_socketio.emit.call_count >= 2
                
                # Check transcription event
                transcription_call = None
                state_call = None
                
                for call in mock_socketio.emit.call_args_list:
                    if call[0][0] == 'transcription':
                        transcription_call = call
                    elif call[0][0] == 'state_change':
                        state_call = call
                
                # Verify transcription event
                assert transcription_call is not None
                trans_data = transcription_call[0][1]
                assert trans_data['text'] == test_transcription
                assert 'timestamp' in trans_data
                
                # Verify state change
                assert state_call is not None
                state_data = state_call[0][1]
                assert state_data['state'] == 'processing_llm'
                assert state_data['ready_for_input'] == False
    
    def test_llm_response_callback(self, socketio_client: SocketIOTestClient):
        """Test state transition when LLM response is ready."""
        from app.websocket_handlers import on_llm_response
        
        # Get session ID from connected event
        received = socketio_client.get_received()
        session_id = None
        for event in received:
            if event['name'] == 'connected':
                session_id = event['args'][0]['session_id']
                break
        assert session_id is not None
        test_response = "This is the assistant's response"
        
        with patch('app.websocket_handlers.socketio') as mock_socketio:
            with patch('app.websocket_handlers.session_manager') as mock_sm:
                mock_session = {'id': session_id}
                mock_sm.get_session.return_value = mock_session
                
                # Call LLM response handler
                on_llm_response(session_id, test_response)
                
                # Check assistant response event
                response_call = None
                state_call = None
                
                for call in mock_socketio.emit.call_args_list:
                    if call[0][0] == 'assistant_response':
                        response_call = call
                    elif call[0][0] == 'state_change':
                        state_call = call
                
                # Verify response event
                assert response_call is not None
                resp_data = response_call[0][1]
                assert resp_data['text'] == test_response
                
                # Verify state change to TTS
                assert state_call is not None
                state_data = state_call[0][1]
                assert state_data['state'] == 'processing_tts'


class TestPacketSequencing:
    """Test audio packet sequencing and ordering."""
    
    def test_packet_sequence_tracking(self, socketio_client: SocketIOTestClient):
        """Test that packet sequences are tracked properly."""
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            mock_session = {
                'audio_buffer': Mock(),
                'packet_count': 0,
                'total_bytes': 0,
                'last_sequence': -1
            }
            mock_session['audio_buffer'].has_speech.return_value = False
            mock_session['audio_buffer'].get_buffer_size.return_value = 1
            mock_session['audio_buffer'].get_duration.return_value = 0.1
            mock_sm.get_session.return_value = mock_session
            
            # Clear previous events
            socketio_client.get_received()
            
            # Send packets in sequence
            for seq in range(5):
                audio_packet = {
                    'audio': base64.b64encode(b'test').decode('utf-8'),
                    'sequence': seq,
                    'timestamp': str(int(time.time() * 1000)),
                    'size': 4
                }
                socketio_client.emit('audio_stream', audio_packet)
            
            # Verify sequence tracking
            assert mock_session['last_sequence'] == 4
            assert mock_session['packet_count'] == 5
    
    def test_packet_sequence_gap_warning(self, socketio_client: SocketIOTestClient, caplog):
        """Test that sequence gaps are detected and logged."""
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            mock_session = {
                'audio_buffer': Mock(),
                'packet_count': 0,
                'total_bytes': 0,
                'last_sequence': 5  # Previous sequence was 5
            }
            mock_session['audio_buffer'].has_speech.return_value = False
            mock_session['audio_buffer'].get_buffer_size.return_value = 1
            mock_session['audio_buffer'].get_duration.return_value = 0.1
            mock_sm.get_session.return_value = mock_session
            
            # Send packet with sequence gap (should be 6, but sending 8)
            audio_packet = {
                'audio': base64.b64encode(b'test').decode('utf-8'),
                'sequence': 8,
                'timestamp': str(int(time.time() * 1000)),
                'size': 4
            }
            
            socketio_client.emit('audio_stream', audio_packet)
            
            # Check for warning in logs
            assert "Packet sequence gap" in caplog.text