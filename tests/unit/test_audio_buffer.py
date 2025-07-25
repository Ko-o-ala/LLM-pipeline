"""
Unit tests for audio buffer management.

Tests audio chunk buffering, silence detection, format detection,
and audio processing functionality.
"""
import pytest
import tempfile
import os
from unittest.mock import Mock, patch, MagicMock
import io

from app.audio_buffer import AudioBuffer


class TestAudioBuffer:
    """Test AudioBuffer class functionality."""
    
    def test_init_default_values(self):
        """Test AudioBuffer initialization with default values."""
        buffer = AudioBuffer()
        
        assert buffer.sample_rate == 16000
        assert buffer.silence_threshold == 500
        assert buffer.silence_duration == 1.5
        assert len(buffer.chunks) == 0
        assert buffer.total_duration == 0
    
    def test_init_custom_values(self):
        """Test AudioBuffer initialization with custom values."""
        buffer = AudioBuffer(
            sample_rate=22050,
            silence_threshold=300,
            silence_duration=2.0
        )
        
        assert buffer.sample_rate == 22050
        assert buffer.silence_threshold == 300
        assert buffer.silence_duration == 2.0
    
    def test_add_chunk(self, audio_chunks):
        """Test adding audio chunks to buffer."""
        buffer = AudioBuffer()
        
        for i, chunk in enumerate(audio_chunks):
            buffer.add_chunk(chunk)
            assert len(buffer.chunks) == i + 1
        
        assert len(buffer.chunks) == len(audio_chunks)
    
    def test_add_empty_chunk(self):
        """Test adding empty chunk is ignored."""
        buffer = AudioBuffer()
        buffer.add_chunk(b'')
        
        assert len(buffer.chunks) == 0
    
    def test_add_none_chunk(self):
        """Test adding None chunk is ignored."""
        buffer = AudioBuffer()
        buffer.add_chunk(None)
        
        assert len(buffer.chunks) == 0
    
    def test_clear(self, audio_chunks):
        """Test clearing the buffer."""
        buffer = AudioBuffer()
        
        for chunk in audio_chunks:
            buffer.add_chunk(chunk)
        
        assert len(buffer.chunks) > 0
        buffer.clear()
        assert len(buffer.chunks) == 0
        assert buffer.total_duration == 0
    
    def test_get_audio_data_empty(self):
        """Test getting audio data from empty buffer."""
        buffer = AudioBuffer()
        data = buffer.get_audio_data()
        
        assert data == b''
    
    def test_get_audio_data_with_chunks(self, audio_chunks):
        """Test getting audio data from buffer with chunks."""
        buffer = AudioBuffer()
        
        for chunk in audio_chunks:
            buffer.add_chunk(chunk)
        
        data = buffer.get_audio_data()
        expected = b''.join(audio_chunks)
        assert data == expected
    
    def test_get_duration_empty(self):
        """Test getting duration from empty buffer."""
        buffer = AudioBuffer()
        duration = buffer.get_duration()
        
        assert duration == 0
    
    def test_get_duration_with_chunks(self):
        """Test getting duration estimation from buffer."""
        buffer = AudioBuffer(sample_rate=16000)
        
        # Add chunk with known size (100 bytes = 50 samples at 16-bit)
        buffer.add_chunk(b'\x00' * 100)
        
        duration = buffer.get_duration()
        expected_duration = 50 / 16000  # samples / sample_rate
        assert abs(duration - expected_duration) < 0.001
    
    def test_is_empty_true(self):
        """Test is_empty returns True for empty buffer."""
        buffer = AudioBuffer()
        assert buffer.is_empty() == True
    
    def test_is_empty_false(self, sample_audio_data):
        """Test is_empty returns False for non-empty buffer."""
        buffer = AudioBuffer()
        buffer.add_chunk(sample_audio_data)
        assert buffer.is_empty() == False
    
    def test_detect_format_wav(self, sample_audio_data):
        """Test WAV format detection."""
        buffer = AudioBuffer()
        buffer.add_chunk(sample_audio_data)
        
        format_type = buffer.detect_format()
        assert format_type == 'wav'
    
    def test_detect_format_webm(self, sample_webm_data):
        """Test WebM format detection."""
        buffer = AudioBuffer()
        buffer.add_chunk(sample_webm_data)
        
        format_type = buffer.detect_format()
        assert format_type == 'webm'
    
    def test_detect_format_mp3(self, sample_mp3_data):
        """Test MP3 format detection."""
        buffer = AudioBuffer()
        buffer.add_chunk(sample_mp3_data)
        
        format_type = buffer.detect_format()
        assert format_type == 'mp3'
    
    def test_detect_format_unknown(self):
        """Test unknown format detection."""
        buffer = AudioBuffer()
        buffer.add_chunk(b'unknown_format_data')
        
        format_type = buffer.detect_format()
        assert format_type == 'unknown'
    
    def test_detect_format_empty(self):
        """Test format detection on empty buffer."""
        buffer = AudioBuffer()
        format_type = buffer.detect_format()
        assert format_type == 'unknown'
    
    @patch('app.audio_buffer.AudioSegment')
    def test_has_silence_with_silence(self, mock_audio_segment):
        """Test silence detection when silence is present."""
        buffer = AudioBuffer(silence_threshold=500, silence_duration=1.0)
        buffer.add_chunk(b'audio_data')
        
        # Mock AudioSegment to simulate silence
        mock_segment = Mock()
        mock_segment.silence.return_value = 2000  # 2 seconds of silence
        mock_audio_segment.from_file.return_value = mock_segment
        
        has_silence = buffer.has_silence()
        assert has_silence == True
    
    @patch('app.audio_buffer.AudioSegment')
    def test_has_silence_without_silence(self, mock_audio_segment):
        """Test silence detection when no silence is present."""
        buffer = AudioBuffer(silence_threshold=500, silence_duration=1.0)
        buffer.add_chunk(b'audio_data')
        
        # Mock AudioSegment to simulate no silence
        mock_segment = Mock()
        mock_segment.silence.return_value = 500  # 0.5 seconds of silence
        mock_audio_segment.from_file.return_value = mock_segment
        
        has_silence = buffer.has_silence()
        assert has_silence == False
    
    @patch('app.audio_buffer.AudioSegment')
    def test_has_silence_empty_buffer(self, mock_audio_segment):
        """Test silence detection on empty buffer."""
        buffer = AudioBuffer()
        has_silence = buffer.has_silence()
        assert has_silence == False
        
        # AudioSegment should not be called for empty buffer
        mock_audio_segment.from_file.assert_not_called()
    
    @patch('app.audio_buffer.AudioSegment')
    def test_has_silence_exception_handling(self, mock_audio_segment):
        """Test silence detection handles exceptions gracefully."""
        buffer = AudioBuffer()
        buffer.add_chunk(b'invalid_audio_data')
        
        # Mock AudioSegment to raise exception
        mock_audio_segment.from_file.side_effect = Exception("Invalid audio format")
        
        has_silence = buffer.has_silence()
        assert has_silence == False
    
    def test_export_to_wav_empty_buffer(self):
        """Test exporting empty buffer to WAV."""
        buffer = AudioBuffer()
        wav_data = buffer.export_to_wav()
        
        assert wav_data is None
    
    @patch('app.audio_buffer.AudioSegment')
    def test_export_to_wav_success(self, mock_audio_segment):
        """Test successful WAV export."""
        buffer = AudioBuffer()
        buffer.add_chunk(b'audio_data')
        
        # Mock AudioSegment and export
        mock_segment = Mock()
        mock_export_data = b'wav_exported_data'
        
        mock_io = Mock()
        mock_io.getvalue.return_value = mock_export_data
        
        with patch('io.BytesIO', return_value=mock_io):
            mock_audio_segment.from_file.return_value = mock_segment
            
            wav_data = buffer.export_to_wav()
            
            assert wav_data == mock_export_data
            mock_segment.export.assert_called_once_with(mock_io, format="wav")
    
    @patch('app.audio_buffer.AudioSegment')
    def test_export_to_wav_exception_handling(self, mock_audio_segment):
        """Test WAV export handles exceptions gracefully."""
        buffer = AudioBuffer()
        buffer.add_chunk(b'invalid_audio_data')
        
        # Mock AudioSegment to raise exception
        mock_audio_segment.from_file.side_effect = Exception("Export failed")
        
        wav_data = buffer.export_to_wav()
        assert wav_data is None
    
    def test_maxlen_enforcement(self):
        """Test that buffer enforces maximum length."""
        # Create buffer with small maxlen for testing
        buffer = AudioBuffer()
        # Access the deque directly to test maxlen behavior
        
        # Add more chunks than maxlen
        for i in range(1200):  # More than default maxlen of 1000
            buffer.add_chunk(f'chunk_{i}'.encode())
        
        # Should have exactly maxlen chunks
        assert len(buffer.chunks) <= 1000
    
    def test_chunk_size_handling(self):
        """Test handling of various chunk sizes."""
        buffer = AudioBuffer()
        
        # Test small chunk
        buffer.add_chunk(b'small')
        assert len(buffer.chunks) == 1
        
        # Test large chunk
        large_chunk = b'x' * 10000
        buffer.add_chunk(large_chunk)
        assert len(buffer.chunks) == 2
        
        # Test normal chunk
        normal_chunk = b'x' * 1024
        buffer.add_chunk(normal_chunk)
        assert len(buffer.chunks) == 3


class TestAudioBufferIntegration:
    """Integration tests for AudioBuffer with real audio data."""
    
    def test_real_wav_file_processing(self, temp_audio_file):
        """Test processing a real WAV file."""
        buffer = AudioBuffer()
        
        # Read the temporary WAV file
        with open(temp_audio_file, 'rb') as f:
            audio_data = f.read()
        
        buffer.add_chunk(audio_data)
        
        assert not buffer.is_empty()
        assert buffer.detect_format() == 'wav'
        assert buffer.get_duration() > 0
    
    def test_chunked_audio_processing(self, temp_audio_file):
        """Test processing audio in chunks."""
        buffer = AudioBuffer()
        
        # Read file in chunks
        with open(temp_audio_file, 'rb') as f:
            while True:
                chunk = f.read(1024)
                if not chunk:
                    break
                buffer.add_chunk(chunk)
        
        assert not buffer.is_empty()
        assert len(buffer.chunks) > 1  # Should have multiple chunks
    
    @patch('app.audio_buffer.AudioSegment')
    def test_silence_detection_workflow(self, mock_audio_segment):
        """Test complete silence detection workflow."""
        buffer = AudioBuffer(silence_threshold=400, silence_duration=1.0)
        
        # Add some audio chunks
        for i in range(5):
            buffer.add_chunk(f'audio_chunk_{i}'.encode() + b'\x00' * 100)
        
        # Mock silence detection
        mock_segment = Mock()
        mock_segment.silence.return_value = 1500  # 1.5 seconds
        mock_audio_segment.from_file.return_value = mock_segment
        
        has_silence = buffer.has_silence()
        
        assert has_silence == True
        mock_audio_segment.from_file.assert_called_once()
    
    def test_format_detection_priority(self):
        """Test format detection with multiple format signatures."""
        buffer = AudioBuffer()
        
        # Add data that could match multiple formats (WAV should win)
        mixed_data = b'RIFF' + b'\x00' * 50 + b'\xff\xfb' + b'\x00' * 50
        buffer.add_chunk(mixed_data)
        
        format_type = buffer.detect_format()
        assert format_type == 'wav'  # WAV should be detected first


class TestAudioBufferPerformance:
    """Performance and stress tests for AudioBuffer."""
    
    def test_large_buffer_performance(self):
        """Test performance with large number of chunks."""
        buffer = AudioBuffer()
        
        # Add many chunks
        num_chunks = 500
        for i in range(num_chunks):
            buffer.add_chunk(f'chunk_{i}'.encode() + b'\x00' * 1000)
        
        # Should handle large buffers efficiently
        assert len(buffer.chunks) <= 1000  # Respects maxlen
        
        # Operations should still work
        assert not buffer.is_empty()
        assert buffer.get_duration() > 0
        data = buffer.get_audio_data()
        assert isinstance(data, bytes)
    
    def test_memory_efficient_operations(self):
        """Test that operations are memory efficient."""
        buffer = AudioBuffer()
        
        # Add chunks and verify memory doesn't grow indefinitely
        initial_chunk_count = len(buffer.chunks)
        
        for i in range(2000):  # More than maxlen
            buffer.add_chunk(b'x' * 1000)
        
        # Should not exceed maxlen
        assert len(buffer.chunks) <= 1000
        
        # Clear should free memory
        buffer.clear()
        assert len(buffer.chunks) == 0


class TestAudioBufferErrorHandling:
    """Test error handling and edge cases."""
    
    def test_corrupted_audio_data(self):
        """Test handling of corrupted audio data."""
        buffer = AudioBuffer()
        
        # Add obviously corrupted data
        corrupted_data = b'\x00\xff\x00\xff' * 100
        buffer.add_chunk(corrupted_data)
        
        # Should not crash
        format_type = buffer.detect_format()
        assert format_type == 'unknown'
        
        duration = buffer.get_duration()
        assert duration >= 0
    
    def test_invalid_audio_parameters(self):
        """Test handling of invalid audio parameters."""
        # Test negative sample rate
        with pytest.raises((ValueError, TypeError)):
            AudioBuffer(sample_rate=-1000)
        
        # Test zero sample rate
        with pytest.raises((ValueError, ZeroDivisionError)):
            AudioBuffer(sample_rate=0)
    
    def test_buffer_state_consistency(self):
        """Test that buffer maintains consistent state."""
        buffer = AudioBuffer()
        
        # Various operations should maintain consistency
        buffer.add_chunk(b'test1')
        duration1 = buffer.get_duration()
        
        buffer.add_chunk(b'test2')
        duration2 = buffer.get_duration()
        
        # Duration should increase or stay same (never decrease)
        assert duration2 >= duration1
        
        # Clear should reset everything
        buffer.clear()
        assert buffer.is_empty()
        assert buffer.get_duration() == 0
        assert buffer.get_audio_data() == b''