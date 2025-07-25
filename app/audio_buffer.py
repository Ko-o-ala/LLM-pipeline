"""Audio buffer management and speech detection.

This module provides the AudioBuffer class that manages incoming audio chunks
and implements speech detection algorithms to determine when a complete utterance
has been received for processing.

Key responsibilities:
1. Buffer management: Accumulates audio chunks from streaming input
2. Speech detection: Determines when speech has ended based on silence
3. Format conversion: Converts WebM/Opus to PCM/WAV for processing
4. Duration tracking: Monitors total audio duration for timeouts

The AudioBuffer uses a combination of:
- Time-based silence detection (configurable silence duration)
- Buffer size limits (minimum and maximum durations)
- Chunk counting for validation

Audio Flow:
    WebM/Opus chunks → Buffer → Silence Detection → PCM/WAV conversion

Configuration:
    AUDIO_SAMPLE_RATE: Target sample rate for audio (default: 16000 Hz)
    AUDIO_CHUNK_SIZE: Expected chunk size (default: 4096 bytes)
    SILENCE_THRESHOLD: RMS threshold for silence (default: 500)
    SILENCE_DURATION: Seconds of silence before processing (default: 1.5s)
"""

import numpy as np
import io
import wave
import logging
import time
from collections import deque
from typing import Optional, List, Deque
from flask import current_app
import av
from scipy import signal

logger = logging.getLogger(__name__)

class AudioBuffer:
    """Manages audio chunks and detects speech boundaries.
    
    This class implements a buffering system for streaming audio input,
    with intelligent speech detection to determine when a complete utterance
    has been received. It handles WebM/Opus format from browser recording
    and converts to PCM/WAV for speech recognition.
    
    The speech detection algorithm uses:
    1. Silence duration: Detects end of speech after configured silence
    2. Buffer limits: Enforces minimum and maximum recording durations
    3. Chunk validation: Ensures sufficient audio before processing
    
    Attributes:
        sample_rate: Target audio sample rate in Hz
        chunk_size: Expected size of audio chunks in bytes
        silence_threshold: RMS threshold for silence detection (unused in WebM)
        silence_duration: Seconds of silence to detect speech end
        buffer: Queue of audio chunks
        total_duration: Estimated total audio duration
        _last_chunk_time: Timestamp of last received chunk
    """
    
    def __init__(self, 
                 sample_rate: Optional[int] = None, 
                 chunk_size: Optional[int] = None, 
                 silence_threshold: Optional[int] = None, 
                 silence_duration: Optional[float] = None) -> None:
        """Initialize audio buffer with configuration.
        
        Args:
            sample_rate: Audio sample rate in Hz (default: from config)
            chunk_size: Expected chunk size in bytes (default: from config)
            silence_threshold: RMS threshold for silence (default: from config)
            silence_duration: Seconds of silence before processing (default: from config)
        """
        self.sample_rate: int = sample_rate or current_app.config.get('AUDIO_SAMPLE_RATE', 16000)
        self.chunk_size: int = chunk_size or current_app.config.get('AUDIO_CHUNK_SIZE', 4096)
        self.silence_threshold: int = silence_threshold or current_app.config.get('SILENCE_THRESHOLD', 500)
        self.silence_duration: float = silence_duration or current_app.config.get('SILENCE_DURATION', 1.5)
        
        self.buffer: Deque[bytes] = deque()
        self.audio_format: Optional[str] = None
        self.total_duration: float = 0.0
        self.last_speech_time: float = 0.0
        self._last_chunk_time: float = 0.0
        
    def add_chunk(self, audio_chunk: bytes) -> None:
        """Add audio chunk to buffer and update duration estimates.
        
        This method handles incoming audio chunks from the WebSocket stream.
        It validates the chunk, adds it to the buffer, and updates timing
        information used for speech detection.
        
        The duration estimation is approximate since WebM/Opus chunks have
        variable sizes. The actual duration is determined during decoding.
        
        Args:
            audio_chunk: Raw audio bytes from the client (WebM/Opus format)
            
        Raises:
            Exception: If there's an error processing the chunk
        """
        try:
            # Validate chunk
            if not audio_chunk:
                logger.warning("Received empty audio chunk")
                return
            
            chunk_size = len(audio_chunk)
            logger.debug(f"Adding chunk #{len(self.buffer)+1} - size: {chunk_size} bytes")
            
            # Add chunk to buffer
            self.buffer.append(audio_chunk)
            
            # Track when we received this chunk for silence detection
            self._last_chunk_time = time.time()
            
            # Estimate duration (rough estimate based on chunk size)
            # WebM chunks don't have a fixed size, so this is approximate
            # Assumes ~2 bytes per sample at 16kHz (very rough)
            chunk_duration = chunk_size / (self.sample_rate * 2)  # Rough estimate
            self.total_duration += chunk_duration
            
            logger.info(f"Buffer state - chunks: {len(self.buffer)}, total_size: {sum(len(c) for c in self.buffer)} bytes, est_duration: {self.total_duration:.2f}s")
            
            # Log first few bytes for debugging WebM format
            if chunk_size > 0:
                preview = ' '.join(f'{b:02x}' for b in audio_chunk[:min(16, chunk_size)])
                logger.debug(f"Chunk preview (first 16 bytes): {preview}")
            
        except Exception as e:
            logger.exception(f"Error adding audio chunk: {str(e)}")
            raise
    
    def has_speech(self) -> bool:
        """Check if buffer contains complete speech ready for processing.
        
        This method implements the core speech detection algorithm that determines
        when to process buffered audio. Since WebM/Opus chunks can't be decoded
        individually, it uses time-based and size-based heuristics.
        
        The algorithm considers:
        1. Minimum duration: Ensures at least 0.5s of audio (avoid noise)
        2. Maximum duration: Prevents recordings over 30s
        3. Silence detection: Triggers processing after configured silence
        4. Minimum chunks: Requires at least 3 chunks for validity
        
        Returns:
            bool: True if speech is complete and ready for processing
            
        Note:
            This doesn't analyze audio content, only timing and buffer state.
            Actual speech/silence detection happens after WebM decoding.
        """
        try:
            if not self.buffer:
                logger.debug("has_speech: Buffer is empty")
                return False
            
            # Get audio data size
            data_size = sum(len(chunk) for chunk in self.buffer)
            logger.debug(f"has_speech: Buffer has {len(self.buffer)} chunks, {data_size} bytes, duration: {self.total_duration:.2f}s")
            
            # For WebM chunks from the browser, we can't decode individual chunks
            # Use time-based and size-based heuristics instead
            
            # Minimum speech duration (avoid processing tiny sounds)
            min_speech_duration = 0.5
            if self.total_duration < min_speech_duration:
                logger.debug(f"has_speech: Duration too short ({self.total_duration:.2f}s < {min_speech_duration}s)")
                return False
            
            # Maximum duration to prevent too long recordings
            max_speech_duration = 30.0
            if self.total_duration > max_speech_duration:
                logger.info(f"has_speech: Max duration reached ({self.total_duration:.2f}s)")
                return True
            
            # Track when we last received audio
            current_time = time.time()
            if hasattr(self, '_last_chunk_time') and self._last_chunk_time > 0:
                silence_gap = current_time - self._last_chunk_time
                logger.debug(f"has_speech: Time since last chunk: {silence_gap:.2f}s")
                
                # If we haven't received audio for silence_duration seconds, speech has ended
                if silence_gap > self.silence_duration:
                    logger.info(f"has_speech: Silence detected ({silence_gap:.2f}s > {self.silence_duration}s)")
                    return True
            
            # Need minimum chunks before considering it speech
            min_chunks = 3
            if len(self.buffer) < min_chunks:
                logger.debug(f"has_speech: Not enough chunks yet ({len(self.buffer)} < {min_chunks})")
                return False
            
            # No speech end detected yet
            return False
            
        except Exception as e:
            logger.error(f"has_speech: Error detecting speech: {str(e)}", exc_info=True)
            # Fallback: process if we have significant data
            return len(self.buffer) > 10
    
    def has_audio(self) -> bool:
        """Check if buffer has any audio data.
        
        Simple check for whether any audio chunks are buffered.
        Used to determine if there's audio to process on stop events.
        
        Returns:
            bool: True if buffer contains any audio chunks
        """
        return len(self.buffer) > 0
    
    def get_audio(self) -> bytes:
        """Get all audio data from buffer as concatenated bytes.
        
        Combines all buffered chunks into a single byte stream.
        This returns the raw WebM/Opus data that needs to be decoded
        before it can be processed by speech recognition.
        
        Returns:
            bytes: Concatenated audio data in WebM/Opus format
        """
        if not self.buffer:
            return b''
        
        # Concatenate all chunks
        audio_data = b''.join(self.buffer)
        return audio_data
    
    def clear(self) -> None:
        """Clear the audio buffer and reset state.
        
        Removes all buffered audio chunks and resets timing information.
        This is called after audio has been processed or when starting
        a new recording session.
        
        Logs statistics about the cleared buffer for debugging.
        """
        buffer_size = len(self.buffer)
        total_bytes = sum(len(c) for c in self.buffer) if self.buffer else 0
        
        self.buffer.clear()
        self.total_duration = 0.0
        self.last_speech_time = 0.0
        self._last_chunk_time = 0.0
        
        logger.info(f"Audio buffer cleared - had {buffer_size} chunks, {total_bytes} bytes")
    
    def _decode_webm_to_pcm(self, audio_data: bytes) -> Optional[np.ndarray]:
        """Decode WebM/Opus audio to PCM using PyAV.
        
        This method handles the complex task of decoding WebM container
        with Opus codec to raw PCM samples. It includes:
        1. Container parsing and stream detection
        2. Audio frame decoding
        3. Channel conversion (stereo to mono)
        4. Sample rate conversion if needed
        
        The WebM format is used by browsers for MediaRecorder API.
        Opus is the audio codec providing good quality at low bitrates.
        
        Args:
            audio_data: Raw WebM/Opus audio bytes
            
        Returns:
            Optional[np.ndarray]: Decoded audio as float32 numpy array,
                                or None if decoding fails
                                
        Note:
            PyAV is used instead of ffmpeg subprocess for better performance
            and error handling in a server environment.
        """
        try:
            logger.debug(f"_decode_webm_to_pcm: Starting decode of {len(audio_data)} bytes")
            
            # Log first few bytes to check format (should be WebM header)
            if len(audio_data) > 4:
                header = ' '.join(f'{b:02x}' for b in audio_data[:4])
                logger.debug(f"_decode_webm_to_pcm: Data header: {header}")
            
            # Create a BytesIO object from the audio data
            audio_io = io.BytesIO(audio_data)
            
            # Open the WebM container
            logger.debug("_decode_webm_to_pcm: Opening WebM container")
            container = av.open(audio_io, format='webm')
            
            # Get the audio stream
            audio_stream = None
            for i, s in enumerate(container.streams):
                logger.debug(f"_decode_webm_to_pcm: Stream {i} - type: {s.type}, codec: {s.codec.name if s.codec else 'unknown'}")
                if s.type == 'audio':
                    audio_stream = s
                    break
            
            if not audio_stream:
                logger.error("_decode_webm_to_pcm: No audio stream found")
                container.close()
                return None
            
            logger.info(f"_decode_webm_to_pcm: Audio stream - codec: {audio_stream.codec.name}, rate: {audio_stream.sample_rate}Hz, channels: {audio_stream.channels}")
            
            # Collect audio frames
            audio_frames: List[np.ndarray] = []
            frame_count = 0
            for frame in container.decode(audio_stream):
                frame_count += 1
                # Convert to numpy array
                array = frame.to_ndarray()
                audio_frames.append(array)
                if frame_count <= 3:
                    logger.debug(f"_decode_webm_to_pcm: Frame {frame_count} - shape: {array.shape}, dtype: {array.dtype}")
            
            logger.debug(f"_decode_webm_to_pcm: Decoded {frame_count} frames")
            
            if not audio_frames:
                logger.warning("_decode_webm_to_pcm: No audio frames decoded")
                container.close()
                return None
            
            # Concatenate all frames properly
            # Each frame is shape (channels, samples) - need to concatenate along time axis
            if len(audio_frames) == 1:
                audio_array = audio_frames[0]
            else:
                # Concatenate along the time axis (axis=1 for (channels, samples))
                audio_array = np.concatenate(audio_frames, axis=1)
            
            logger.debug(f"_decode_webm_to_pcm: Concatenated array shape: {audio_array.shape}")
            
            # Convert to mono if needed (should be mono already based on channels=1)
            if len(audio_array.shape) > 1:
                if audio_array.shape[0] > 1:  # Multiple channels
                    logger.debug("_decode_webm_to_pcm: Converting multi-channel to mono")
                    audio_array = np.mean(audio_array, axis=0)
                else:  # Single channel, just reshape
                    logger.debug("_decode_webm_to_pcm: Reshaping single channel audio")
                    audio_array = audio_array.flatten()
            
            logger.debug(f"_decode_webm_to_pcm: After mono conversion shape: {audio_array.shape}")
            
            # Resample if necessary (OpenAI Whisper expects 16kHz)
            if audio_stream.sample_rate != self.sample_rate:
                logger.debug(f"_decode_webm_to_pcm: Resampling from {audio_stream.sample_rate}Hz to {self.sample_rate}Hz")
                logger.debug(f"_decode_webm_to_pcm: Input samples: {len(audio_array)}")
                
                # Calculate resampling ratio
                resample_ratio = self.sample_rate / audio_stream.sample_rate
                new_length = int(len(audio_array) * resample_ratio)
                logger.debug(f"_decode_webm_to_pcm: Resampling ratio: {resample_ratio:.3f}, new_length: {new_length}")
                
                # Use scipy's resample for high-quality resampling
                audio_array = signal.resample(audio_array, new_length)
                logger.debug(f"_decode_webm_to_pcm: After resampling samples: {len(audio_array)}")
            
            container.close()
            logger.info(f"_decode_webm_to_pcm: Successfully decoded to {len(audio_array)} samples")
            return audio_array
            
        except Exception as e:
            logger.exception(f"_decode_webm_to_pcm: Error decoding WebM audio: {str(e)}")
            return None
    
    def get_audio_as_wav(self) -> Optional[bytes]:
        """Get buffered audio as WAV format bytes.
        
        Converts the buffered WebM/Opus audio to WAV format suitable for
        speech recognition APIs. The conversion process:
        1. Concatenates all buffered chunks
        2. Decodes WebM/Opus to PCM samples
        3. Normalizes to 16-bit PCM
        4. Packages as WAV with proper headers
        
        The output format is:
        - Channels: 1 (mono)
        - Sample rate: As configured (typically 16kHz)
        - Bit depth: 16-bit signed integer
        
        Returns:
            Optional[bytes]: WAV file bytes ready for STT, or None if conversion fails
            
        Note:
            This is the primary method used to prepare audio for OpenAI Whisper.
        """
        try:
            audio_data = self.get_audio()
            if not audio_data:
                return None
            
            # Decode WebM to PCM
            audio_array = self._decode_webm_to_pcm(audio_data)
            if audio_array is None:
                return None
            
            # Normalize audio to 16-bit PCM range
            audio_array = np.clip(audio_array, -1.0, 1.0)
            audio_array = (audio_array * 32767).astype(np.int16)
            
            # Create WAV file in memory
            wav_io = io.BytesIO()
            with wave.open(wav_io, 'wb') as wav_file:
                wav_file.setnchannels(1)  # Mono
                wav_file.setsampwidth(2)  # 16-bit
                wav_file.setframerate(self.sample_rate)
                wav_file.writeframes(audio_array.tobytes())
            
            wav_io.seek(0)
            return wav_io.read()
            
        except Exception as e:
            logger.error(f"Error converting to WAV: {str(e)}", exc_info=True)
            return None
    
    def get_duration(self) -> float:
        """Get estimated total duration of buffered audio in seconds.
        
        Returns the accumulated duration estimate based on chunk sizes.
        This is approximate for WebM format and may not reflect actual
        audio duration until decoded.
        
        Returns:
            float: Estimated audio duration in seconds
        """
        return self.total_duration
    
    def get_buffer_size(self) -> int:
        """Get number of chunks in buffer.
        
        Returns the count of audio chunks currently buffered.
        Useful for debugging and monitoring buffer state.
        
        Returns:
            int: Number of chunks in the buffer
        """
        return len(self.buffer)