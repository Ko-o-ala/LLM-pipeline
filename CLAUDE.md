# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a real-time voice assistant application that provides a WebSocket-based interface for voice conversations using:
- OpenAI Whisper for speech-to-text (STT)
- AWS Bedrock Claude for language processing (LLM)
- OpenAI TTS for text-to-speech
- Flask-SocketIO for real-time WebSocket communication

## Key Architecture Components

### Voice Processing Pipeline
The core flow is: `Audio Input → STT → LLM → TTS → Audio Output`

1. **WebSocket Handler** (`app/websocket_handlers.py`): Manages client connections and audio streaming
2. **Audio Buffer** (`app/audio_buffer.py`): Accumulates audio chunks and detects speech boundaries
3. **Voice Processor** (`app/voice_processor.py`): Orchestrates the STT → LLM → TTS pipeline
4. **Speech Service** (`app/speech_service.py`): Handles OpenAI Whisper STT and TTS
5. **LLM Service** (`app/llm_service.py`): Manages AWS Bedrock Claude interactions
6. **Session Manager** (`app/session_manager.py`): Tracks user sessions and conversation history
7. **Main Routes** (`app/main.py`): Health checks, configuration status, and test endpoints

### Client-Server Communication
- Uses Socket.IO for bidirectional real-time communication
- Audio streams from client in base64-encoded chunks
- Server processes complete utterances when silence is detected
- Responses stream back as audio chunks
- **Barge-in Support**: User can interrupt assistant speech by starting to speak, which immediately stops TTS streaming

### Client Implementations
1. **Web Client** (`static/js/voice_client_streaming.js`): Full-featured web UI with settings panel
2. **Embedded Client** (`static/js/embedded_voice_client.js`): Minimal logging-based client for embedded devices
   - Automatic voice activity detection (VAD)
   - 3-second silence detection for automatic recording stop
   - No UI elements, console logging only
   - Special handling for 'sound' disconnect reason with custom hook support
   - Alert sound playback on sound-based disconnect

## Development Commands

### Setup
```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy environment configuration
cp .env.example .env
# Edit .env with your API keys (OpenAI and AWS)
```

### Running the Application
```bash
# Development mode (uses run.py entry point)
python run.py

# Production with gunicorn
gunicorn -k eventlet -w 1 -b 0.0.0.0:5000 "app:create_app()"
```

### Testing
```bash
# Install test dependencies (requirements-dev.txt required)
pip install -r requirements-dev.txt

# Run all tests
pytest

# Run with coverage
pytest --cov=app --cov-report=html

# Run specific test categories
pytest tests/unit/
pytest tests/integration/
pytest tests/performance/ -m performance
```

### Code Quality
Based on CI configuration:
```bash
# Security checks
bandit -r app
safety check

# Pre-commit hooks (configuration file required)
pre-commit run --all-files
```

## Important Configuration

### Environment Variables
Key variables in `.env` (see `.env.example` for complete configuration):
- `OPENAI_API_KEY`: Required for STT and TTS
- `AWS_ACCESS_KEY_ID` & `AWS_SECRET_ACCESS_KEY`: Required for Bedrock Claude
- `AWS_REGION`: AWS region (default: ap-northeast-2)
- `LLM_AWS_REGION`: AWS region for Bedrock LLM (default: us-east-1)
- `BEDROCK_MODEL_ID`: Claude model (default: us.anthropic.claude-sonnet-4-20250514-v1:0)
- `BEDROCK_MAX_TOKENS`: Maximum response tokens (default: 1024)
- `BEDROCK_TEMPERATURE`: LLM creativity 0.0-1.0 (default: 0.7)
- `REDIS_ENABLED` & `REDIS_URL`: Optional, for session persistence
- `FLASK_ENV`: Set to `development` or `production`
- `CORS_ORIGINS`: Allowed CORS origins
- `AUDIO_SAMPLE_RATE`: Audio processing (default: 16000 Hz)
- `SESSION_TIMEOUT` & `MAX_CONVERSATION_LENGTH`: Session configuration
- `OPENAI_TTS_MODEL`: TTS model (default: tts-1)
- `OPENAI_TTS_VOICE`: TTS voice (default: alloy)
- `OPENAI_WHISPER_MODEL`: STT model (default: whisper-1)

### Audio Processing Settings
- Sample rate: 16000 Hz (required by OpenAI)
- Audio format: WebM from client, converted internally  
- Silence detection: 1.5 seconds of silence triggers processing (configurable via SILENCE_DURATION)
- Audio chunk size: 4096 bytes (configurable via AUDIO_CHUNK_SIZE)

## WebSocket Events

### Client → Server
- `connect`: Establish connection
- `disconnect`: Clean up on disconnection
- `audio_stream`: Stream audio chunks (includes `isFirstChunk` flag for barge-in detection)
- `stop_recording`: Force process remaining audio
- `text_input`: Send text directly (bypasses STT)
- `get_conversation_history`: Retrieve chat history
- `clear_conversation`: Clear chat history
- `restore_session`: Restore previous session
- `interrupt_assistant`: Interrupt TTS streaming for user barge-in
- `test_binary`: Test binary data transmission (debug)

### Server → Client
- `connected`: Connection acknowledgment with config
- `transcription`: STT result
- `assistant_response`: LLM text response
- `audio_response`: TTS audio chunks (MP3 format)
- `state_change`: Processing state updates
- `error`: Error notifications and pipeline errors
- `audio_received`: Audio chunk acknowledgment
- `conversation_history`: Array of conversation messages
- `conversation_cleared`: Confirmation of cleared history
- `session_restored`: Session restoration status
- `recording_stopped`: Recording stop acknowledgment with stats
- `assistant_interrupted`: Confirmation of assistant interruption (barge-in)
- `test_response`: Binary test responses (debug)
- `ping_flush`: Connection flush ping (internal)

## Session Management
- Sessions are identified by Socket.IO session ID
- Conversation history is maintained per session
- Rate limiting: 1,800 audio submissions per minute per session
- Automatic session cleanup on disconnect
- Optional session restoration across reconnections

## Testing Considerations
- Mock external services (OpenAI, AWS Bedrock) in tests
- Use `socketio.test_client()` for WebSocket testing
- Test audio buffer behavior with various chunk sizes
- Verify rate limiting and error handling
