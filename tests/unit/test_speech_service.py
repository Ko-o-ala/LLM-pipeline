"""
Unit tests for speech service (OpenAI Whisper STT and TTS integration).

Tests speech-to-text transcription, text-to-speech synthesis,
audio format handling, and error scenarios.
"""
import pytest
import asyncio
import tempfile
import os
from unittest.mock import Mock, patch, AsyncMock, MagicMock
import io

from app.speech_service import SpeechService


class TestSpeechService:
    """Test SpeechService class functionality."""
    
    def test_init_default_values(self):
        """Test SpeechService initialization with default values."""
        service = SpeechService()
        
        assert service.api_key == 'test-openai-key'  # From TestConfig
        assert service.whisper_model == 'whisper-1'
        assert service.tts_model == 'tts-1'
        assert service.tts_voice == 'alloy'
        assert service.client is not None
    
    def test_init_custom_values(self):
        """Test SpeechService initialization with custom values."""
        service = SpeechService(
            api_key='custom-key',
            whisper_model='whisper-large',
            tts_model='tts-1-hd',
            tts_voice='nova'
        )
        
        assert service.api_key == 'custom-key'
        assert service.whisper_model == 'whisper-large'
        assert service.tts_model == 'tts-1-hd'
        assert service.tts_voice == 'nova'
    
    @patch('app.speech_service.OpenAI')
    def test_client_initialization(self, mock_openai):
        """Test OpenAI client initialization."""
        mock_client = Mock()
        mock_openai.return_value = mock_client
        
        service = SpeechService(api_key='test-key')
        
        mock_openai.assert_called_once_with(api_key='test-key')
        assert service.client == mock_client
    
    def test_detect_audio_format_wav(self, sample_audio_data):
        """Test WAV format detection."""
        service = SpeechService()
        format_type = service._detect_audio_format(sample_audio_data)
        assert format_type == 'wav'
    
    def test_detect_audio_format_webm(self, sample_webm_data):
        """Test WebM format detection."""
        service = SpeechService()
        format_type = service._detect_audio_format(sample_webm_data)
        assert format_type == 'webm'
    
    def test_detect_audio_format_mp3(self, sample_mp3_data):
        """Test MP3 format detection."""
        service = SpeechService()
        format_type = service._detect_audio_format(sample_mp3_data)
        assert format_type == 'mp3'
    
    def test_detect_audio_format_unknown(self):
        """Test unknown format detection."""
        service = SpeechService()
        unknown_data = b'unknown_audio_format'
        format_type = service._detect_audio_format(unknown_data)
        assert format_type == 'wav'  # Default fallback
    
    def test_detect_audio_format_empty(self):
        """Test format detection with empty data."""
        service = SpeechService()
        format_type = service._detect_audio_format(b'')
        assert format_type == 'wav'  # Default fallback
    
    @pytest.mark.asyncio
    async def test_transcribe_audio_success(self, mock_openai_client, sample_audio_data):
        """Test successful audio transcription."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock successful transcription
        mock_response = Mock()
        mock_response.text = "This is a test transcription"
        mock_openai_client.audio.transcriptions.create.return_value = mock_response
        
        result = await service.transcribe_audio(sample_audio_data)
        
        assert result == "This is a test transcription"
        mock_openai_client.audio.transcriptions.create.assert_called_once()
        
        # Check call arguments
        call_args = mock_openai_client.audio.transcriptions.create.call_args
        assert call_args[1]['model'] == 'whisper-1'
        assert call_args[1]['language'] is None  # Default
        assert 'file' in call_args[1]
    
    @pytest.mark.asyncio
    async def test_transcribe_audio_with_language(self, mock_openai_client, sample_audio_data):
        """Test audio transcription with specified language."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.text = "This is English text"
        mock_openai_client.audio.transcriptions.create.return_value = mock_response
        
        result = await service.transcribe_audio(sample_audio_data, language='en')
        
        assert result == "This is English text"
        
        # Check language parameter
        call_args = mock_openai_client.audio.transcriptions.create.call_args
        assert call_args[1]['language'] == 'en'
    
    @pytest.mark.asyncio
    async def test_transcribe_audio_empty_data(self, mock_openai_client):
        """Test transcription with empty audio data."""
        service = SpeechService()
        service.client = mock_openai_client
        
        result = await service.transcribe_audio(b'')
        
        assert result is None
        mock_openai_client.audio.transcriptions.create.assert_not_called()
    
    @pytest.mark.asyncio
    async def test_transcribe_audio_api_error(self, mock_openai_client, sample_audio_data):
        """Test transcription with API error."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock API error
        mock_openai_client.audio.transcriptions.create.side_effect = Exception("API Error")
        
        result = await service.transcribe_audio(sample_audio_data)
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_transcribe_audio_format_detection(self, mock_openai_client):
        """Test transcription with different audio formats."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.text = "Transcription result"
        mock_openai_client.audio.transcriptions.create.return_value = mock_response
        
        # Test WebM format
        webm_data = b'\x1a\x45\xdf\xa3' + b'\x00' * 100
        result = await service.transcribe_audio(webm_data)
        
        assert result == "Transcription result"
        
        # Check that file was created with correct extension
        call_args = mock_openai_client.audio.transcriptions.create.call_args
        file_obj = call_args[1]['file']
        assert hasattr(file_obj, 'name')
        assert file_obj.name.endswith('.webm')
    
    @pytest.mark.asyncio
    async def test_generate_speech_success(self, mock_openai_client):
        """Test successful speech generation."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock successful TTS
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'audio_chunk_1', b'audio_chunk_2']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        text = "Hello, this is a test."
        result = await service.generate_speech(text)
        
        assert result == b'audio_chunk_1audio_chunk_2'
        mock_openai_client.audio.speech.create.assert_called_once()
        
        # Check call arguments
        call_args = mock_openai_client.audio.speech.create.call_args
        assert call_args[1]['model'] == 'tts-1'
        assert call_args[1]['voice'] == 'alloy'
        assert call_args[1]['input'] == text
    
    @pytest.mark.asyncio
    async def test_generate_speech_custom_voice(self, mock_openai_client):
        """Test speech generation with custom voice."""
        service = SpeechService(tts_voice='nova')
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'audio_data']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        result = await service.generate_speech("Test text", voice='echo')
        
        assert result == b'audio_data'
        
        # Check voice parameter (should use override)
        call_args = mock_openai_client.audio.speech.create.call_args
        assert call_args[1]['voice'] == 'echo'
    
    @pytest.mark.asyncio
    async def test_generate_speech_empty_text(self, mock_openai_client):
        """Test speech generation with empty text."""
        service = SpeechService()
        service.client = mock_openai_client
        
        result = await service.generate_speech('')
        
        assert result is None
        mock_openai_client.audio.speech.create.assert_not_called()
    
    @pytest.mark.asyncio
    async def test_generate_speech_api_error(self, mock_openai_client):
        """Test speech generation with API error."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock API error
        mock_openai_client.audio.speech.create.side_effect = Exception("TTS API Error")
        
        result = await service.generate_speech("Test text")
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_generate_speech_streaming(self, mock_openai_client):
        """Test streaming speech generation."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock streaming response
        async def mock_callback(audio_data):
            assert audio_data in [b'chunk1', b'chunk2', b'chunk3']
        
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'chunk1', b'chunk2', b'chunk3']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        result = await service.generate_speech_streaming("Test text", callback=mock_callback)
        
        assert result == b'chunk1chunk2chunk3'
        mock_openai_client.audio.speech.create.assert_called_once()
    
    @pytest.mark.asyncio
    async def test_generate_speech_streaming_no_callback(self, mock_openai_client):
        """Test streaming speech generation without callback."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'audio_data']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        result = await service.generate_speech_streaming("Test text")
        
        assert result == b'audio_data'
    
    @pytest.mark.asyncio
    async def test_generate_speech_streaming_callback_error(self, mock_openai_client):
        """Test streaming speech generation with callback error."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock callback that raises exception
        async def error_callback(audio_data):
            raise Exception("Callback error")
        
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'audio_data']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        # Should not raise exception, just log error
        result = await service.generate_speech_streaming("Test text", callback=error_callback)
        
        assert result == b'audio_data'
    
    def test_validate_audio_format_wav(self, sample_audio_data):
        """Test WAV audio validation."""
        service = SpeechService()
        is_valid = service.validate_audio_format(sample_audio_data)
        assert is_valid == True
    
    def test_validate_audio_format_webm(self, sample_webm_data):
        """Test WebM audio validation."""
        service = SpeechService()
        is_valid = service.validate_audio_format(sample_webm_data)
        assert is_valid == True
    
    def test_validate_audio_format_mp3(self, sample_mp3_data):
        """Test MP3 audio validation."""
        service = SpeechService()
        is_valid = service.validate_audio_format(sample_mp3_data)
        assert is_valid == True
    
    def test_validate_audio_format_invalid(self):
        """Test invalid audio format validation."""
        service = SpeechService()
        invalid_data = b'invalid_audio_format'
        is_valid = service.validate_audio_format(invalid_data)
        assert is_valid == False
    
    def test_validate_audio_format_empty(self):
        """Test empty audio validation."""
        service = SpeechService()
        is_valid = service.validate_audio_format(b'')
        assert is_valid == False
    
    def test_validate_audio_format_too_small(self):
        """Test audio that's too small to be valid."""
        service = SpeechService()
        small_data = b'tiny'
        is_valid = service.validate_audio_format(small_data)
        assert is_valid == False


class TestSpeechServiceIntegration:
    """Integration tests for SpeechService with file operations."""
    
    @pytest.mark.asyncio
    async def test_transcribe_with_temp_file(self, mock_openai_client, temp_audio_file):
        """Test transcription using temporary file."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.text = "File transcription result"
        mock_openai_client.audio.transcriptions.create.return_value = mock_response
        
        # Read file and transcribe
        with open(temp_audio_file, 'rb') as f:
            audio_data = f.read()
        
        result = await service.transcribe_audio(audio_data)
        
        assert result == "File transcription result"
    
    @pytest.mark.asyncio
    async def test_end_to_end_speech_workflow(self, mock_openai_client):
        """Test complete STT -> TTS workflow."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock transcription
        mock_transcription = Mock()
        mock_transcription.text = "Transcribed text"
        mock_openai_client.audio.transcriptions.create.return_value = mock_transcription
        
        # Mock TTS
        mock_tts_response = Mock()
        mock_tts_response.iter_bytes.return_value = [b'synthesized_audio']
        mock_openai_client.audio.speech.create.return_value = mock_tts_response
        
        # Transcribe audio
        audio_input = b'RIFF' + b'\x00' * 100  # Fake WAV
        transcription = await service.transcribe_audio(audio_input)
        
        # Generate speech from transcription
        synthesized_audio = await service.generate_speech(transcription)
        
        assert transcription == "Transcribed text"
        assert synthesized_audio == b'synthesized_audio'
    
    @pytest.mark.asyncio
    async def test_multiple_concurrent_requests(self, mock_openai_client):
        """Test handling multiple concurrent requests."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock responses
        mock_response = Mock()
        mock_response.text = "Concurrent transcription"
        mock_openai_client.audio.transcriptions.create.return_value = mock_response
        
        # Create multiple concurrent transcription requests
        audio_data = b'RIFF' + b'\x00' * 100
        tasks = [
            service.transcribe_audio(audio_data) for _ in range(5)
        ]
        
        results = await asyncio.gather(*tasks)
        
        assert all(result == "Concurrent transcription" for result in results)
        assert mock_openai_client.audio.transcriptions.create.call_count == 5


class TestSpeechServiceErrorHandling:
    """Test error handling and edge cases."""
    
    @pytest.mark.asyncio
    async def test_api_key_missing(self):
        """Test behavior with missing API key."""
        # This should be handled by config validation in production
        service = SpeechService(api_key=None)
        
        # Client should still be created (OpenAI handles missing key)
        assert service.client is not None
    
    @pytest.mark.asyncio
    async def test_corrupted_audio_handling(self, mock_openai_client):
        """Test handling of corrupted audio data."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Mock API to reject corrupted audio
        mock_openai_client.audio.transcriptions.create.side_effect = Exception("Invalid audio format")
        
        corrupted_audio = b'\x00\xff' * 100
        result = await service.transcribe_audio(corrupted_audio)
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_very_long_text_generation(self, mock_openai_client):
        """Test TTS with very long text."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'long_audio_data']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        # Very long text
        long_text = "This is a very long text. " * 1000
        result = await service.generate_speech(long_text)
        
        assert result == b'long_audio_data'
    
    @pytest.mark.asyncio
    async def test_special_characters_in_text(self, mock_openai_client):
        """Test TTS with special characters."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.iter_bytes.return_value = [b'special_audio']
        mock_openai_client.audio.speech.create.return_value = mock_response
        
        # Text with special characters
        special_text = "Hello! How are you? I'm fine. €100 costs a lot. 😊"
        result = await service.generate_speech(special_text)
        
        assert result == b'special_audio'
    
    @pytest.mark.asyncio
    async def test_network_timeout_simulation(self, mock_openai_client):
        """Test handling of network timeouts."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Simulate timeout
        import asyncio
        mock_openai_client.audio.transcriptions.create.side_effect = asyncio.TimeoutError("Request timeout")
        
        audio_data = b'RIFF' + b'\x00' * 100
        result = await service.transcribe_audio(audio_data)
        
        assert result is None
    
    @pytest.mark.asyncio
    async def test_rate_limit_handling(self, mock_openai_client):
        """Test handling of API rate limits."""
        service = SpeechService()
        service.client = mock_openai_client
        
        # Simulate rate limit error
        class RateLimitError(Exception):
            pass
        
        mock_openai_client.audio.speech.create.side_effect = RateLimitError("Rate limit exceeded")
        
        result = await service.generate_speech("Test text")
        
        assert result is None


class TestSpeechServiceConfiguration:
    """Test service configuration and options."""
    
    def test_voice_options(self):
        """Test different voice options."""
        voices = ['alloy', 'echo', 'fable', 'onyx', 'nova', 'shimmer']
        
        for voice in voices:
            service = SpeechService(tts_voice=voice)
            assert service.tts_voice == voice
    
    def test_model_options(self):
        """Test different model options."""
        # Whisper models
        whisper_models = ['whisper-1']
        for model in whisper_models:
            service = SpeechService(whisper_model=model)
            assert service.whisper_model == model
        
        # TTS models
        tts_models = ['tts-1', 'tts-1-hd']
        for model in tts_models:
            service = SpeechService(tts_model=model)
            assert service.tts_model == model
    
    @pytest.mark.asyncio
    async def test_language_parameter_handling(self, mock_openai_client):
        """Test language parameter handling for transcription."""
        service = SpeechService()
        service.client = mock_openai_client
        
        mock_response = Mock()
        mock_response.text = "Language test"
        mock_openai_client.audio.transcriptions.create.return_value = mock_response
        
        audio_data = b'RIFF' + b'\x00' * 100
        
        # Test various language codes
        languages = ['en', 'es', 'fr', 'de', 'it', 'pt', 'ru', 'ja', 'ko', 'zh']
        
        for lang in languages:
            result = await service.transcribe_audio(audio_data, language=lang)
            assert result == "Language test"
            
            # Verify language was passed correctly
            call_args = mock_openai_client.audio.transcriptions.create.call_args
            assert call_args[1]['language'] == lang
    
    def test_service_reinitialization(self):
        """Test service reinitialization with different parameters."""
        # Create service with default params
        service1 = SpeechService()
        
        # Create service with custom params
        service2 = SpeechService(
            api_key='different-key',
            whisper_model='whisper-large',
            tts_model='tts-1-hd',
            tts_voice='nova'
        )
        
        # Should be independent instances
        assert service1.api_key != service2.api_key
        assert service1.whisper_model != service2.whisper_model
        assert service1.tts_model != service2.tts_model
        assert service1.tts_voice != service2.tts_voice