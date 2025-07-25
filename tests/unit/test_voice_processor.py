"""Tests for voice_processor module."""

import pytest
import asyncio
from unittest.mock import Mock, patch, AsyncMock, MagicMock
import numpy as np
from io import BytesIO

from app.voice_processor import VoiceProcessor
from app.session_manager import SessionManager


class TestVoiceProcessor:
    """Test VoiceProcessor core functionality."""

    def test_initialization(self):
        """Test VoiceProcessor initialization."""
        processor = VoiceProcessor()
        assert processor.speech_service is not None
        assert processor.llm_service is not None
        assert processor.session_manager is not None
        assert isinstance(processor.active_sessions, set)

    @pytest.mark.asyncio
    async def test_process_audio_success(self, mock_speech_service, mock_llm_service):
        """Test successful audio processing pipeline."""
        # Setup
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        processor.llm_service = mock_llm_service
        
        session_id = "test_session"
        audio_data = b"fake_audio_data"
        callbacks = {
            'on_transcription': Mock(),
            'on_llm_token': Mock(),
            'on_audio_chunk': Mock(),
            'on_complete': Mock(),
            'on_error': Mock()
        }
        
        # Mock transcription
        mock_speech_service.transcribe_audio.return_value = "Hello, how are you?"
        
        # Mock LLM response
        async def mock_stream():
            yield "I'm doing well, "
            yield "thank you for asking!"
        
        mock_llm_service.get_completion_stream.return_value = mock_stream()
        
        # Mock TTS
        async def mock_tts_stream():
            yield b"audio_chunk_1"
            yield b"audio_chunk_2"
        
        mock_speech_service.text_to_speech_stream.return_value = mock_tts_stream()
        
        # Execute
        await processor.process_audio(session_id, audio_data, callbacks)
        
        # Verify
        callbacks['on_transcription'].assert_called_once_with("Hello, how are you?")
        assert callbacks['on_llm_token'].call_count == 2
        assert callbacks['on_audio_chunk'].call_count == 2
        callbacks['on_complete'].assert_called_once()
        callbacks['on_error'].assert_not_called()

    @pytest.mark.asyncio
    async def test_process_audio_transcription_error(self, mock_speech_service):
        """Test audio processing with transcription error."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        
        session_id = "test_session"
        audio_data = b"fake_audio_data"
        callbacks = {'on_error': Mock()}
        
        # Mock transcription error
        mock_speech_service.transcribe_audio.side_effect = Exception("Transcription failed")
        
        # Execute
        await processor.process_audio(session_id, audio_data, callbacks)
        
        # Verify
        callbacks['on_error'].assert_called_once()
        error_call = callbacks['on_error'].call_args[0][0]
        assert "Transcription failed" in error_call

    @pytest.mark.asyncio
    async def test_process_text_direct_input(self, mock_llm_service, mock_speech_service):
        """Test processing text input directly (bypass STT)."""
        processor = VoiceProcessor()
        processor.llm_service = mock_llm_service
        processor.speech_service = mock_speech_service
        
        session_id = "test_session"
        text_input = "What's the weather like?"
        callbacks = {
            'on_llm_token': Mock(),
            'on_audio_chunk': Mock(),
            'on_complete': Mock()
        }
        
        # Mock LLM response
        async def mock_stream():
            yield "The weather is sunny today."
        
        mock_llm_service.get_completion_stream.return_value = mock_stream()
        
        # Mock TTS
        async def mock_tts_stream():
            yield b"audio_chunk"
        
        mock_speech_service.text_to_speech_stream.return_value = mock_tts_stream()
        
        # Execute
        await processor.process_text(session_id, text_input, callbacks)
        
        # Verify
        callbacks['on_llm_token'].assert_called_once_with("The weather is sunny today.")
        callbacks['on_audio_chunk'].assert_called_once()
        callbacks['on_complete'].assert_called_once()

    @pytest.mark.asyncio
    async def test_concurrent_session_handling(self, mock_speech_service, mock_llm_service):
        """Test handling multiple concurrent sessions."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        processor.llm_service = mock_llm_service
        
        # Setup mock responses
        mock_speech_service.transcribe_audio.return_value = "Test message"
        
        async def mock_stream():
            yield "Response"
        
        mock_llm_service.get_completion_stream.return_value = mock_stream()
        
        async def mock_tts_stream():
            yield b"audio"
        
        mock_speech_service.text_to_speech_stream.return_value = mock_tts_stream()
        
        # Create multiple sessions
        sessions = [f"session_{i}" for i in range(5)]
        callbacks = [{'on_complete': Mock()} for _ in range(5)]
        
        # Execute concurrent processing
        tasks = []
        for session_id, callback_set in zip(sessions, callbacks):
            task = processor.process_audio(session_id, b"audio", callback_set)
            tasks.append(task)
        
        await asyncio.gather(*tasks)
        
        # Verify all sessions completed
        for callback_set in callbacks:
            callback_set['on_complete'].assert_called_once()
        
        # Verify active sessions are tracked
        assert len(processor.active_sessions) == 0  # All should be completed

    def test_is_session_active(self):
        """Test session activity tracking."""
        processor = VoiceProcessor()
        session_id = "test_session"
        
        # Initially not active
        assert not processor.is_session_active(session_id)
        
        # Add to active sessions
        processor.active_sessions.add(session_id)
        assert processor.is_session_active(session_id)
        
        # Remove from active sessions
        processor.active_sessions.remove(session_id)
        assert not processor.is_session_active(session_id)

    @pytest.mark.asyncio
    async def test_session_cleanup_on_error(self, mock_speech_service):
        """Test that sessions are cleaned up on error."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        
        session_id = "test_session"
        callbacks = {'on_error': Mock()}
        
        # Mock transcription error
        mock_speech_service.transcribe_audio.side_effect = Exception("Error")
        
        # Execute
        await processor.process_audio(session_id, b"audio", callbacks)
        
        # Verify session is not active after error
        assert session_id not in processor.active_sessions


class TestVoiceProcessorIntegration:
    """Integration tests for VoiceProcessor."""

    @pytest.mark.asyncio
    async def test_full_pipeline_with_session_manager(self, mock_speech_service, mock_llm_service):
        """Test full pipeline with session management."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        processor.llm_service = mock_llm_service
        
        session_id = "test_session"
        
        # Create session
        processor.session_manager.create_session(session_id)
        
        # Mock services
        mock_speech_service.transcribe_audio.return_value = "Hello"
        
        async def mock_stream():
            yield "Hi there!"
        
        mock_llm_service.get_completion_stream.return_value = mock_stream()
        
        async def mock_tts_stream():
            yield b"audio"
        
        mock_speech_service.text_to_speech_stream.return_value = mock_tts_stream()
        
        # Process audio
        callbacks = {'on_complete': Mock()}
        await processor.process_audio(session_id, b"audio", callbacks)
        
        # Verify conversation history was updated
        session = processor.session_manager.get_session(session_id)
        history = processor.session_manager.get_conversation_history(session_id)
        assert len(history) == 2  # User message and assistant response

    @pytest.mark.asyncio
    async def test_streaming_response_callbacks(self, mock_speech_service, mock_llm_service):
        """Test that streaming callbacks are called correctly."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        processor.llm_service = mock_llm_service
        
        session_id = "test_session"
        llm_tokens = []
        audio_chunks = []
        
        callbacks = {
            'on_transcription': Mock(),
            'on_llm_token': lambda token: llm_tokens.append(token),
            'on_audio_chunk': lambda chunk: audio_chunks.append(chunk),
            'on_complete': Mock()
        }
        
        # Mock services
        mock_speech_service.transcribe_audio.return_value = "Test"
        
        async def mock_llm_stream():
            for token in ["Hello", " ", "world", "!"]:
                yield token
        
        mock_llm_service.get_completion_stream.return_value = mock_llm_stream()
        
        async def mock_tts_stream():
            for i in range(3):
                yield f"chunk_{i}".encode()
        
        mock_speech_service.text_to_speech_stream.return_value = mock_tts_stream()
        
        # Execute
        await processor.process_audio(session_id, b"audio", callbacks)
        
        # Verify streaming
        assert llm_tokens == ["Hello", " ", "world", "!"]
        assert len(audio_chunks) == 3
        assert audio_chunks[0] == b"chunk_0"


class TestVoiceProcessorErrorHandling:
    """Test error handling in VoiceProcessor."""

    @pytest.mark.asyncio
    async def test_llm_service_error(self, mock_speech_service, mock_llm_service):
        """Test handling of LLM service errors."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        processor.llm_service = mock_llm_service
        
        session_id = "test_session"
        callbacks = {'on_error': Mock()}
        
        # Mock successful transcription
        mock_speech_service.transcribe_audio.return_value = "Test"
        
        # Mock LLM error
        async def mock_error_stream():
            yield "Start of response..."
            raise Exception("LLM API error")
        
        mock_llm_service.get_completion_stream.return_value = mock_error_stream()
        
        # Execute
        await processor.process_audio(session_id, b"audio", callbacks)
        
        # Verify error handling
        callbacks['on_error'].assert_called_once()
        assert "LLM API error" in callbacks['on_error'].call_args[0][0]

    @pytest.mark.asyncio
    async def test_tts_service_error(self, mock_speech_service, mock_llm_service):
        """Test handling of TTS service errors."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        processor.llm_service = mock_llm_service
        
        session_id = "test_session"
        callbacks = {'on_error': Mock()}
        
        # Mock successful transcription and LLM
        mock_speech_service.transcribe_audio.return_value = "Test"
        
        async def mock_llm_stream():
            yield "Response"
        
        mock_llm_service.get_completion_stream.return_value = mock_llm_stream()
        
        # Mock TTS error
        async def mock_tts_error():
            raise Exception("TTS synthesis failed")
            yield  # Make it a generator
        
        mock_speech_service.text_to_speech_stream.return_value = mock_tts_error()
        
        # Execute
        await processor.process_audio(session_id, b"audio", callbacks)
        
        # Verify error handling
        callbacks['on_error'].assert_called()

    @pytest.mark.asyncio
    async def test_empty_audio_handling(self, mock_speech_service):
        """Test handling of empty audio input."""
        processor = VoiceProcessor()
        processor.speech_service = mock_speech_service
        
        session_id = "test_session"
        callbacks = {'on_error': Mock()}
        
        # Mock empty transcription
        mock_speech_service.transcribe_audio.return_value = ""
        
        # Execute
        await processor.process_audio(session_id, b"", callbacks)
        
        # Verify appropriate handling
        # Should either skip processing or handle gracefully
        # Depends on implementation details