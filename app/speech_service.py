"""OpenAI integration for speech-to-text and text-to-speech services.

This module provides a unified interface for audio processing using OpenAI's
Whisper (STT) and TTS APIs. It handles audio format conversions, error recovery,
and supports both synchronous and asynchronous operations.

Key Features:
1. Speech-to-Text: Whisper API for accurate transcription
2. Text-to-Speech: High-quality voice synthesis with multiple voices
3. Streaming TTS: Sentence-based streaming for reduced latency
4. Format Validation: Supports WAV, MP3, and WebM formats
5. Error Handling: Graceful fallback and retry logic

Architecture:
- Uses OpenAI Python SDK for API interactions
- Supports eventlet-compatible synchronous methods
- Async methods use thread pool executor for non-blocking
- Automatic client reinitialization on failure

Configuration:
    OPENAI_API_KEY: Required API key for authentication
    OPENAI_WHISPER_MODEL: STT model (default: whisper-1)
    OPENAI_TTS_MODEL: TTS model (default: tts-1)
    OPENAI_TTS_VOICE: Default voice (default: alloy)

Voices:
    - alloy: Neutral and balanced
    - echo: Smooth and calming
    - fable: Expressive and animated
    - onyx: Deep and authoritative
    - nova: Warm and friendly
    - shimmer: Clear and energetic
"""

import io
import logging
import asyncio
import os
from typing import Optional, AsyncGenerator, List, Any, Dict
import openai
from flask import current_app
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)

class SpeechService:
    """Service for speech processing using OpenAI's Whisper and TTS APIs.
    
    This service provides comprehensive audio processing capabilities:
    - Speech-to-Text: Converts audio to text using Whisper
    - Text-to-Speech: Generates natural speech from text
    - Format validation and conversion
    - Multi-language support
    
    The service handles API authentication, error recovery, and provides
    both synchronous (for eventlet) and asynchronous interfaces.
    
    Attributes:
        client: OpenAI client instance for API calls
    """
    
    def __init__(self) -> None:
        """Initialize speech service with OpenAI client.
        
        Attempts to create an OpenAI client using API key from
        Flask configuration or environment variables.
        """
        self.client: Optional[openai.OpenAI] = None
        self._init_client()
    
    def _init_client(self) -> None:
        """Initialize OpenAI client with API key.
        
        Attempts to get API key from:
        1. Flask application configuration (if available)
        2. Environment variables (fallback)
        
        The client is reinitialized if it fails, providing resilience
        to temporary API issues or configuration changes.
        """
        try:
            # Try to get from Flask config first, then fallback to direct env access
            api_key: Optional[str] = None
            if current_app:
                api_key = current_app.config.get('OPENAI_API_KEY')
            
            # Fallback to direct environment variable access
            if not api_key:
                api_key = os.getenv('OPENAI_API_KEY')
            
            if api_key:
                self.client = openai.OpenAI(api_key=api_key)
                logger.info("OpenAI client initialized successfully")
            else:
                logger.warning("OpenAI API key not found in config or environment")
        except Exception as e:
            logger.error(f"Failed to initialize OpenAI client: {str(e)}")
            self.client = None
    
    def transcribe_audio_sync(self, audio_data: bytes, language: Optional[str] = None) -> Optional[str]:
        """Transcribe audio to text synchronously using Whisper.
        
        This method is designed for eventlet compatibility, making blocking
        calls to the OpenAI API. It converts audio data to text with high
        accuracy across multiple languages.
        
        The audio is sent as a file-like object to the Whisper API, which
        automatically detects the language if not specified.
        
        Args:
            audio_data: Audio bytes in supported format (WAV, MP3, WebM, etc.)
                       WAV format is preferred for best compatibility
            language: Optional ISO 639-1 language code (e.g., 'en', 'es', 'fr')
                     If not provided, Whisper will auto-detect the language
        
        Returns:
            Optional[str]: Transcribed text if successful, None if failed
            
        Note:
            - Maximum file size: 25MB
            - Supported formats: mp3, mp4, mpeg, mpga, m4a, wav, webm
            - Whisper model used is configurable via OPENAI_WHISPER_MODEL
        """
        if not self.client:
            self._init_client()
            if not self.client:
                logger.error("OpenAI client not initialized")
                return None
        
        try:
            # Create a file-like object from audio data
            audio_file = io.BytesIO(audio_data)
            audio_file.name = "audio.wav"  # OpenAI requires a filename with extension
            
            # Prepare transcription parameters
            params: Dict[str, Any] = {
                "model": "whisper-1",  # Currently the only available model
                "file": audio_file
            }
            
            # Add language hint if provided (improves accuracy)
            if language:
                params["language"] = language
            
            # Use synchronous API
            response = self.client.audio.transcriptions.create(**params)
            
            # Whisper returns a Transcription object with 'text' attribute
            return response.text
            
        except Exception as e:
            logger.error(f"Error transcribing audio: {str(e)}", exc_info=True)
            return None
    
    async def transcribe_audio(self, audio_data: bytes, language: Optional[str] = None) -> Optional[str]:
        """Transcribe audio to text asynchronously using Whisper.
        
        Async wrapper around the synchronous Whisper API using run_in_executor.
        This prevents blocking the event loop while waiting for transcription.
        
        Args:
            audio_data: Audio bytes in supported format (WAV, MP3, WebM, etc.)
            language: Optional ISO 639-1 language code for better accuracy
        
        Returns:
            Optional[str]: Transcribed text if successful, None if failed
            
        Note:
            While this method is async, the underlying OpenAI API is synchronous.
            The async wrapper allows for non-blocking operation in async contexts.
        """
        if not self.client:
            self._init_client()
            if not self.client:
                logger.error("OpenAI client not initialized")
                return None
        
        try:
            # Create a file-like object from audio data
            audio_file = io.BytesIO(audio_data)
            audio_file.name = "audio.wav"
            
            # Prepare parameters
            model = (current_app.config.get('OPENAI_WHISPER_MODEL') if current_app else None) or 'whisper-1'
            params: Dict[str, Any] = {
                "model": model,
                "file": audio_file,
                "response_format": "text"  # Direct text response (no timestamps)
            }
            
            if language:
                params["language"] = language
            
            # Run transcription in executor to avoid blocking
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self.client.audio.transcriptions.create(**params)
            )
            
            # Extract text from response
            transcription = response if isinstance(response, str) else response.text
            logger.info(f"Transcription successful: {transcription[:50]}...")
            return transcription
            
        except Exception as e:
            logger.error(f"Transcription failed: {str(e)}")
            return None
    
    def text_to_speech_sync(self, text: str, voice: Optional[str] = None) -> Optional[bytes]:
        """Convert text to speech synchronously using OpenAI TTS.
        
        Generates natural-sounding speech from text using OpenAI's TTS models.
        This synchronous version is designed for eventlet compatibility.
        
        The TTS API supports multiple voices with different characteristics:
        - alloy: Neutral and balanced
        - echo: Smooth and calming  
        - fable: Expressive and animated
        - onyx: Deep and authoritative
        - nova: Warm and friendly
        - shimmer: Clear and energetic
        
        Args:
            text: Text to convert to speech (max 4096 characters)
            voice: Optional voice selection (default: from config or 'alloy')
        
        Returns:
            Optional[bytes]: MP3 audio data if successful, None if failed
            
        Note:
            - Model options: 'tts-1' (faster) or 'tts-1-hd' (higher quality)
            - Output format is MP3 for broad compatibility
            - Maximum text length: 4096 characters
        """
        if not self.client:
            self._init_client()
            if not self.client:
                logger.error("OpenAI client not initialized")
                return None
        
        try:
            # Use configured voice or default
            voice = voice or \
                   (current_app.config.get('OPENAI_TTS_VOICE') if current_app else None) or \
                   os.getenv('OPENAI_TTS_VOICE', 'alloy')
            model = (current_app.config.get('OPENAI_TTS_MODEL') if current_app else None) or \
                   os.getenv('OPENAI_TTS_MODEL', 'tts-1')
            
            # Validate text length
            if len(text) > 4096:
                logger.warning(f"Text too long ({len(text)} chars), truncating to 4096")
                text = text[:4096]
            
            # Generate speech synchronously
            response = self.client.audio.speech.create(
                model=model,
                voice=voice,
                input=text,
                response_format="pcm"  # PCM for streaming (raw 24kHz 16-bit little-endian)
            )
            
            # Get audio data from response
            audio_data = response.content
            
            logger.info(f"TTS successful: {len(audio_data)} bytes generated for {len(text)} chars")
            return audio_data
            
        except Exception as e:
            logger.error(f"TTS failed: {str(e)}", exc_info=True)
            return None
    
    async def text_to_speech(self, text: str, voice: Optional[str] = None) -> Optional[bytes]:
        """Convert text to speech asynchronously using OpenAI TTS.
        
        Async wrapper around the synchronous TTS API for non-blocking operation.
        Generates high-quality speech suitable for voice assistant responses.
        
        Args:
            text: Text to convert to speech (max 4096 characters)
            voice: Optional voice selection from available options
        
        Returns:
            Optional[bytes]: MP3 audio data if successful, None if failed
            
        Note:
            For streaming responses with lower latency, use text_to_speech_stream
            which processes text in smaller chunks.
        """
        if not self.client:
            self._init_client()
            if not self.client:
                logger.error("OpenAI client not initialized")
                return None
        
        try:
            # Use configured voice or default
            voice = voice or (current_app.config.get('OPENAI_TTS_VOICE') if current_app else None) or os.getenv('OPENAI_TTS_VOICE', 'alloy')
            model = (current_app.config.get('OPENAI_TTS_MODEL') if current_app else None) or os.getenv('OPENAI_TTS_MODEL', 'tts-1')
            
            # Generate speech
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self.client.audio.speech.create(
                    model=model,
                    voice=voice,
                    input=text,
                    response_format="pcm"  # PCM for streaming
                )
            )
            
            # Get audio data
            audio_data = response.content
            
            logger.info(f"TTS successful: {len(audio_data)} bytes generated")
            return audio_data
            
        except Exception as e:
            logger.error(f"TTS failed: {str(e)}")
            return None
    
    async def text_to_speech_stream(self, text: str, voice: Optional[str] = None, chunk_size: int = 8192) -> AsyncGenerator[bytes, None]:
        """Stream text-to-speech with true real-time streaming from OpenAI.
        
        Uses OpenAI's streaming API to receive and yield audio chunks as they are
        generated, providing the lowest possible latency for TTS responses.
        
        The streaming approach provides:
        - Immediate audio playback as chunks arrive
        - No waiting for complete audio generation
        - Lowest possible end-to-end latency
        - Real-time streaming experience
        
        Args:
            text: Text to convert to speech
            voice: Optional voice selection
            chunk_size: Not used - chunk size determined by OpenAI streaming
        
        Yields:
            bytes: Raw PCM byte chunks as they arrive from OpenAI
            
        Note:
            Chunks are raw PCM bytes streamed directly from OpenAI.
            Client should play chunks immediately as they arrive.
        """
        if not self.client:
            self._init_client()
            if not self.client:
                logger.error("OpenAI client not initialized")
                return
        
        try:
            voice = voice or (current_app.config.get('OPENAI_TTS_VOICE') if current_app else None) or os.getenv('OPENAI_TTS_VOICE', 'alloy')
            model = (current_app.config.get('OPENAI_TTS_MODEL') if current_app else None) or os.getenv('OPENAI_TTS_MODEL', 'tts-1')
            
            logger.info(f"Starting real-time TTS streaming for {len(text)} characters")
            
            # Create asyncio queue for streaming chunks
            chunk_queue = asyncio.Queue()
            exception_holder = {'exception': None}
            
            # Get the current event loop to pass to the thread
            loop = asyncio.get_event_loop()
            
            async def stream_worker():
                """Async worker to handle OpenAI streaming response"""
                def sync_stream(event_loop):
                    """Synchronous streaming function to run in thread pool"""
                    try:
                        # Create streaming response
                        with self.client.audio.speech.with_streaming_response.create(
                            model=model,
                            voice=voice,
                            input=text,
                            response_format="pcm",  # PCM for lowest latency
                        ) as response:
                            # Stream chunks as they arrive from OpenAI
                            for chunk in response.iter_bytes(chunk_size=4096):
                                # Put chunks in queue immediately as they arrive
                                future = asyncio.run_coroutine_threadsafe(
                                    chunk_queue.put(chunk),
                                    event_loop
                                )
                                # Wait for the put to complete
                                future.result()
                        # Signal completion
                        future = asyncio.run_coroutine_threadsafe(
                            chunk_queue.put(None),
                            event_loop
                        )
                        future.result()
                    except Exception as e:
                        exception_holder['exception'] = e
                        future = asyncio.run_coroutine_threadsafe(
                            chunk_queue.put(None),
                            event_loop
                        )
                        future.result()
                
                # Run sync streaming in thread pool, passing the event loop
                await loop.run_in_executor(None, sync_stream, loop)
            
            # Start streaming task
            stream_task = asyncio.create_task(stream_worker())
            
            # Yield chunks immediately as they arrive
            chunk_count = 0
            total_bytes = 0
            
            while True:
                # Get chunk from queue (will wait until available)
                chunk_bytes = await chunk_queue.get()
                
                if chunk_bytes is None:
                    # Stream complete or error
                    break
                
                chunk_count += 1
                total_bytes += len(chunk_bytes)
                
                logger.debug(f"Streaming chunk {chunk_count}: {len(chunk_bytes)} bytes")
                yield chunk_bytes
            
            # Wait for streaming task to complete
            await stream_task
            
            # Check for exceptions
            if exception_holder['exception']:
                raise exception_holder['exception']
            
            logger.info(f"Completed streaming {chunk_count} chunks totaling {total_bytes} bytes")
                    
        except Exception as e:
            logger.error(f"TTS streaming failed: {str(e)}")
    
    def _split_into_sentences(self, text: str) -> List[str]:
        """Split text into sentences for streaming TTS.
        
        Uses simple punctuation-based splitting to break text into
        natural sentence boundaries. This enables streaming TTS with
        lower latency.
        
        Args:
            text: Input text to split
            
        Returns:
            List[str]: Text split into sentences
            
        Note:
            This is a simple implementation. For production use,
            consider using NLTK or spaCy for better sentence segmentation.
        """
        sentences: List[str] = []
        current: str = ""
        
        for char in text:
            current += char
            if char in '.!?' and len(current.strip()) > 0:
                sentences.append(current.strip())
                current = ""
        
        if current.strip():
            sentences.append(current.strip())
        
        return sentences
    
    def validate_audio_format(self, audio_data: bytes) -> bool:
        """Validate if audio data is in a format supported by Whisper.
        
        Checks file headers to identify common audio formats accepted
        by the OpenAI Whisper API.
        
        Supported formats:
        - WAV: RIFF/WAVE header
        - MP3: ID3 tag or MPEG sync header
        - WebM: EBML header (common from browser recording)
        
        Args:
            audio_data: Raw audio bytes to validate
            
        Returns:
            bool: True if format is supported, False otherwise
            
        Note:
            This is a basic validation. The API may support additional
            formats not checked here (mp4, m4a, etc.).
        """
        try:
            if len(audio_data) < 12:
                return False
                
            # Check if it's a valid WAV file (RIFF....WAVE)
            if audio_data[:4] == b'RIFF' and audio_data[8:12] == b'WAVE':
                return True
            
            # Check for MP3 formats
            # ID3v2 tag at beginning
            if audio_data[:3] == b'ID3':
                return True
            # MPEG audio sync header (11 bits set)
            if len(audio_data) >= 2 and audio_data[0] == 0xFF and (audio_data[1] & 0xE0) == 0xE0:
                return True
            
            # Check for WebM (EBML header)
            if audio_data[:4] == b'\x1a\x45\xdf\xa3':
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"Audio validation failed: {str(e)}")
            return False
    
    def get_supported_voices(self) -> List[str]:
        """Get list of supported TTS voices.
        
        Returns the available voice options for OpenAI's TTS API.
        Each voice has different characteristics suitable for various use cases.
        
        Returns:
            List[str]: Available voice identifiers
        """
        return ["alloy", "echo", "fable", "onyx", "nova", "shimmer"]
    
    def get_supported_languages(self) -> List[str]:
        """Get list of major supported languages for Whisper transcription.
        
        Whisper supports 99+ languages. This returns the most commonly used ones.
        The model can auto-detect language, but providing a language hint
        improves accuracy.
        
        Returns:
            List[str]: ISO 639-1 language codes for major supported languages
            
        Note:
            This is not exhaustive. Whisper supports many more languages.
            See OpenAI documentation for the complete list.
        """
        return [
            "en",  # English
            "es",  # Spanish  
            "fr",  # French
            "de",  # German
            "it",  # Italian
            "pt",  # Portuguese
            "nl",  # Dutch
            "pl",  # Polish
            "ru",  # Russian
            "ja",  # Japanese
            "ko",  # Korean
            "zh",  # Chinese
            "ar",  # Arabic
            "hi",  # Hindi
            "tr",  # Turkish
            "vi",  # Vietnamese
            "id",  # Indonesian
            "th"   # Thai
        ]