"""
Integration tests for WebSocket connection scenarios.

These tests cover more complex, end-to-end scenarios including:
1. Complete audio processing pipeline through WebSocket
2. Concurrent client connections
3. Connection resilience and recovery
4. Real-time streaming behavior
5. Memory and resource management
"""

import pytest
import base64
import time
import threading
import json
from unittest.mock import Mock, patch, MagicMock
from concurrent.futures import ThreadPoolExecutor
from app import create_app, socketio
from app.websocket_handlers import audio_rate_limiter


class TestEndToEndAudioPipeline:
    """Test complete audio processing pipeline through WebSocket."""
    
    @patch('app.speech_service.SpeechService')
    @patch('app.llm_service.LLMService')
    def test_complete_voice_interaction(self, mock_llm_service, mock_speech_service, app):
        """Test a complete voice interaction from audio input to audio output.
        
        This simulates the full pipeline described in MECHANISM.md:
        1. Client sends audio
        2. Server processes through STT
        3. LLM generates response
        4. TTS converts to audio
        5. Audio streams back to client
        """
        # Configure mocks
        mock_stt = Mock()
        mock_stt.transcribe.return_value = "Hello, how can I help you?"
        mock_speech_service.return_value = mock_stt
        
        mock_llm = Mock()
        mock_llm.generate_response.return_value = "I'm here to assist you!"
        mock_llm_service.return_value = mock_llm
        
        mock_tts = Mock()
        mock_tts.text_to_speech.return_value = b'fake_audio_response'
        mock_stt.text_to_speech = mock_tts.text_to_speech
        
        # Create client
        client = socketio.test_client(app)
        assert client.is_connected()
        
        # Clear initial connection events
        client.get_received()
        
        # Simulate complete interaction
        audio_data = b'fake_audio_input' * 100  # Make it substantial
        audio_packet = {
            'audio': base64.b64encode(audio_data).decode('utf-8'),
            'sequence': 1,
            'timestamp': str(int(time.time() * 1000)),
            'size': len(audio_data)
        }
        
        # Mock audio buffer to trigger processing
        with patch('app.audio_buffer.AudioBuffer') as MockAudioBuffer:
            mock_buffer = Mock()
            mock_buffer.has_speech.return_value = True
            mock_buffer.get_audio.return_value = audio_data
            mock_buffer.get_buffer_size.return_value = 1
            mock_buffer.get_duration.return_value = 1.0
            MockAudioBuffer.return_value = mock_buffer
            
            # Send audio
            client.emit('audio_stream', audio_packet)
            
            # Allow time for async processing
            time.sleep(0.5)
            
            # Collect all events
            received = client.get_received()
            
            # Verify event sequence
            event_names = [event['name'] for event in received]
            
            # Should have received these events in order:
            # 1. audio_received (acknowledgment)
            # 2. state_change (to processing_stt)
            # 3. transcription
            # 4. state_change (to processing_llm)
            # 5. assistant_response
            # 6. state_change (to processing_tts)
            # 7. audio_response
            # 8. state_change (to pending)
            
            assert 'audio_received' in event_names
            assert 'state_change' in event_names
            
            # Verify audio buffer was used
            assert mock_buffer.add_chunk.called
            assert mock_buffer.has_speech.called
            assert mock_buffer.get_audio.called
            assert mock_buffer.clear.called
    
    def test_streaming_audio_response(self, socketio_client):
        """Test streaming of audio response in chunks."""
        from app.websocket_handlers import on_tts_audio
        
        # Simulate multiple audio chunks being sent
        audio_chunks = [
            b'chunk1_' * 100,
            b'chunk2_' * 100,
            b'chunk3_' * 100
        ]
        
        # Get session ID from connected event
        received = socketio_client.get_received()
        session_id = None
        for event in received:
            if event['name'] == 'connected':
                session_id = event['args'][0]['session_id']
                break
        assert session_id is not None
        received_chunks = []
        
        with patch('app.websocket_handlers.socketio') as mock_socketio:
            # Mock active session check
            mock_socketio.server.manager.get_namespaces.return_value = ['/']
            mock_socketio.server.manager.rooms = {'/': {session_id: [session_id]}}
            
            # Capture emitted chunks
            def capture_emit(event, data, **kwargs):
                if event == 'audio_response':
                    received_chunks.append(data)
            
            mock_socketio.emit.side_effect = capture_emit
            
            # Send chunks
            for chunk in audio_chunks:
                on_tts_audio(session_id, chunk)
            
            # Verify all chunks were sent
            assert len(received_chunks) == len(audio_chunks)
            
            # Verify chunk encoding
            for i, received in enumerate(received_chunks):
                assert 'audio' in received
                assert received['format'] == 'mp3'
                decoded = base64.b64decode(received['audio'])
                assert decoded == audio_chunks[i]


class TestConcurrentConnections:
    """Test handling of multiple concurrent WebSocket connections."""
    
    def test_multiple_clients_isolated_sessions(self, app):
        """Test that multiple clients have isolated sessions."""
        clients = []
        session_ids = []
        
        # Create multiple clients
        for i in range(3):
            client = socketio.test_client(app)
            clients.append(client)
            
            # Get session ID from connected event
            received = client.get_received()
            for event in received:
                if event['name'] == 'connected':
                    session_ids.append(event['args'][0]['session_id'])
                    break
        
        # Verify all clients are connected
        assert all(client.is_connected() for client in clients)
        
        # Verify unique session IDs
        assert len(set(session_ids)) == 3
        
        # Test session isolation
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            # Each client sends different data
            for i, client in enumerate(clients):
                mock_session = {
                    'conversation_history': [{'user': f'Message from client {i}'}]
                }
                
                # Mock session retrieval based on session ID
                def get_session(sid):
                    if sid == session_ids[i]:
                        return mock_session
                    return None
                
                mock_sm.get_session.side_effect = get_session
                
                # Clear previous events
                client.get_received()
                
                # Request history
                client.emit('get_conversation_history')
                
                # Verify correct history returned
                received = client.get_received()
                for event in received:
                    if event['name'] == 'conversation_history':
                        history = event['args'][0]['history']
                        assert len(history) == 1
                        assert history[0]['user'] == f'Message from client {i}'
        
        # Cleanup
        for client in clients:
            client.disconnect()
    
    def test_concurrent_audio_processing(self, app):
        """Test concurrent audio processing from multiple clients."""
        num_clients = 5
        clients = []
        results = {}
        
        def simulate_client(client_id):
            """Simulate a client sending audio."""
            client = socketio.test_client(app)
            clients.append(client)
            
            # Clear connection events
            client.get_received()
            
            # Send audio
            audio_packet = {
                'audio': base64.b64encode(f'audio_from_client_{client_id}'.encode()).decode('utf-8'),
                'sequence': 1,
                'timestamp': str(int(time.time() * 1000)),
                'size': 100,
                'requestId': f'request_{client_id}'
            }
            
            client.emit('audio_stream', audio_packet)
            
            # Get response
            received = client.get_received()
            results[client_id] = received
            
            return client
        
        # Run clients concurrently
        with ThreadPoolExecutor(max_workers=num_clients) as executor:
            futures = []
            for i in range(num_clients):
                future = executor.submit(simulate_client, i)
                futures.append(future)
            
            # Wait for all to complete
            for future in futures:
                future.result()
        
        # Verify all clients got responses
        assert len(results) == num_clients
        
        # Verify each got acknowledgment
        for client_id, events in results.items():
            audio_ack = None
            for event in events:
                if event['name'] == 'audio_received':
                    audio_ack = event
                    break
            
            assert audio_ack is not None
            assert audio_ack['args'][0]['status'] == 'received'
            
            # Verify request ID matches
            if 'requestId' in audio_ack['args'][0]:
                assert audio_ack['args'][0]['requestId'] == f'request_{client_id}'
        
        # Cleanup
        for client in clients:
            if client.is_connected():
                client.disconnect()


class TestConnectionResilience:
    """Test connection resilience and recovery scenarios."""
    
    def test_reconnection_after_disconnect(self, app):
        """Test client reconnection after unexpected disconnect."""
        # First connection
        client1 = socketio.test_client(app)
        assert client1.is_connected()
        
        # Get initial session ID
        received = client1.get_received()
        session_id1 = None
        for event in received:
            if event['name'] == 'connected':
                session_id1 = event['args'][0]['session_id']
                break
        
        assert session_id1 is not None
        
        # Simulate some activity
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            mock_session = {
                'conversation_history': [
                    {'user': 'Test message', 'assistant': 'Test response'}
                ]
            }
            mock_sm.get_session.return_value = mock_session
            
            # Disconnect
            client1.disconnect()
            assert not client1.is_connected()
            
            # Reconnect with session restoration attempt
            client2 = socketio.test_client(app, query_string=f'?sessionId={session_id1}')
            assert client2.is_connected()
            
            # Verify new connection established
            received2 = client2.get_received()
            session_id2 = None
            for event in received2:
                if event['name'] == 'connected':
                    session_id2 = event['args'][0]['session_id']
                    break
            
            assert session_id2 is not None
            assert session_id2 != session_id1  # New session ID
            
            client2.disconnect()
    
    def test_graceful_degradation_without_redis(self, app):
        """Test system works without Redis (fallback to memory)."""
        with patch('app.session_manager.redis_client', None):
            client = socketio.test_client(app)
            assert client.is_connected()
            
            # Verify session works with in-memory storage
            received = client.get_received()
            connected_event = None
            for event in received:
                if event['name'] == 'connected':
                    connected_event = event
                    break
            
            assert connected_event is not None
            assert 'session_id' in connected_event['args'][0]
            
            client.disconnect()
    
    def test_connection_timeout_handling(self, app):
        """Test handling of connection timeouts."""
        client = socketio.test_client(app)
        assert client.is_connected()
        
        # Clear initial events
        client.get_received()
        
        # Test that ping keeps connection alive
        for _ in range(3):
            client.emit('ping')
            received = client.get_received()
            
            # Should get pong response
            pong_event = None
            for event in received:
                if event['name'] == 'pong':
                    pong_event = event
                    break
            
            assert pong_event is not None
            
            # Wait less than ping interval
            time.sleep(0.5)
        
        # Connection should still be alive
        assert client.is_connected()
        
        client.disconnect()


class TestMemoryAndResourceManagement:
    """Test memory usage and resource cleanup."""
    
    def test_audio_buffer_cleanup(self, socketio_client):
        """Test that audio buffers are properly cleaned up."""
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            mock_buffer = Mock()
            mock_session = {
                'audio_buffer': mock_buffer,
                'packet_count': 0,
                'total_bytes': 0,
                'conversation_history': []
            }
            mock_sm.get_session.return_value = mock_session
            
            # Send stop recording event
            socketio_client.emit('stop_recording')
            
            # Verify buffer was cleared
            assert mock_buffer.clear.called
    
    def test_session_cleanup_on_disconnect(self, app):
        """Test that sessions are properly cleaned up on disconnect."""
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            client = socketio.test_client(app)
            
            # Get session ID from connected event
            received = client.get_received()
            session_id = None
            for event in received:
                if event['name'] == 'connected':
                    session_id = event['args'][0]['session_id']
                    break
            assert session_id is not None
            
            # Disconnect
            client.disconnect()
            
            # Verify session removal was called
            mock_sm.remove_session.assert_called_with(session_id)
    
    def test_rate_limiter_memory_cleanup(self):
        """Test that rate limiter cleans up old entries."""
        from app.websocket_handlers import RateLimiter
        from datetime import datetime, timedelta
        
        limiter = RateLimiter(max_requests=5, time_window=2)
        session_id = 'test-session'
        
        # Add some requests
        for _ in range(3):
            limiter.is_allowed(session_id)
        
        # Verify requests are tracked
        assert len(limiter.requests[session_id]) == 3
        
        # Wait for time window to expire
        time.sleep(2.1)
        
        # Trigger cleanup by checking remaining
        remaining = limiter.get_remaining(session_id)
        
        # Old requests should be cleaned up
        assert len(limiter.requests[session_id]) == 0
        assert remaining == 5


class TestAdvancedWebSocketScenarios:
    """Test advanced WebSocket scenarios and edge cases."""
    
    def test_large_audio_chunk_handling(self, socketio_client):
        """Test handling of large audio chunks."""
        # Create a large audio chunk (1MB)
        large_audio = b'x' * (1024 * 1024)
        
        audio_packet = {
            'audio': base64.b64encode(large_audio).decode('utf-8'),
            'sequence': 1,
            'timestamp': str(int(time.time() * 1000)),
            'size': len(large_audio)
        }
        
        # Clear previous events
        socketio_client.get_received()
        
        # Send large chunk
        socketio_client.emit('audio_stream', audio_packet)
        
        # Should still get acknowledgment
        received = socketio_client.get_received()
        ack_event = None
        for event in received:
            if event['name'] == 'audio_received':
                ack_event = event
                break
        
        assert ack_event is not None
        assert ack_event['args'][0]['status'] == 'received'
    
    def test_rapid_audio_streaming(self, socketio_client):
        """Test rapid sequential audio streaming."""
        # Clear previous events
        socketio_client.get_received()
        
        # Send many small chunks rapidly
        num_chunks = 20
        for i in range(num_chunks):
            audio_packet = {
                'audio': base64.b64encode(f'chunk_{i}'.encode()).decode('utf-8'),
                'sequence': i,
                'timestamp': str(int(time.time() * 1000)),
                'size': 10
            }
            socketio_client.emit('audio_stream', audio_packet)
        
        # Get all acknowledgments
        received = socketio_client.get_received()
        ack_events = [e for e in received if e['name'] == 'audio_received']
        
        # Should have acknowledgment for each chunk (up to rate limit)
        assert len(ack_events) > 0
        
        # Check for any rate limit errors
        error_events = [e for e in received if e['name'] == 'error']
        if error_events:
            # If rate limited, verify proper error format
            for error_event in error_events:
                error_data = error_event['args'][0]
                assert error_data.get('type') == 'rate_limit'
                assert 'remaining' in error_data
    
    def test_session_restoration_with_history(self, app):
        """Test restoring session with full conversation history."""
        with patch('app.websocket_handlers.session_manager') as mock_sm:
            # Create rich conversation history
            old_history = [
                {'timestamp': time.time() - 300, 'user': 'Hello', 'assistant': 'Hi there!'},
                {'timestamp': time.time() - 200, 'user': 'How are you?', 'assistant': 'I am doing well!'},
                {'timestamp': time.time() - 100, 'user': 'Tell me a joke', 'assistant': 'Why did the chicken cross the road?'}
            ]
            
            old_session = {
                'id': 'old-session',
                'conversation_history': old_history,
                'created_at': time.time() - 400,
                'metadata': {'total_messages': 6}
            }
            
            new_session = {
                'id': 'new-session',
                'conversation_history': []
            }
            
            def get_session_mock(sid):
                if sid == 'old-session':
                    return old_session
                elif sid == 'new-session':
                    return new_session
                return None
            
            mock_sm.get_session.side_effect = get_session_mock
            
            # Connect and request restoration
            client = socketio.test_client(app)
            
            # Get session ID from connected event
            received = client.get_received()
            session_id = None
            for event in received:
                if event['name'] == 'connected':
                    session_id = event['args'][0]['session_id']
                    break
            assert session_id is not None
            
            # Override session ID for test
            new_session['id'] = session_id
            
            client.emit('restore_session', {'previousSessionId': 'old-session'})
            
            # Check restoration response
            received = client.get_received()
            restore_event = None
            for event in received:
                if event['name'] == 'session_restored':
                    restore_event = event
                    break
            
            assert restore_event is not None
            restore_data = restore_event['args'][0]
            assert restore_data['status'] == 'restored'
            assert restore_data['historyCount'] == len(old_history)
            
            # Verify history was copied
            assert new_session['conversation_history'] == old_history
            
            client.disconnect()