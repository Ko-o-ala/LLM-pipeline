# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a real-time voice assistant application integrated with the Kooala sleep/health platform. It provides a WebSocket-based interface for voice conversations using:
- OpenAI Whisper for speech-to-text (STT)
- AWS Bedrock Claude for language processing (LLM) with Kooala API tool integration
- OpenAI TTS for text-to-speech
- Flask-SocketIO for real-time WebSocket communication
- JWT-based authentication via Kooala platform

## Key Architecture Components

### Voice Processing Pipeline
The core flow is: `Audio Input → STT → LLM (with Kooala tools) → TTS → Audio Output`

1. **WebSocket Handler** (`app/websocket_handlers.py`): Manages client connections, authentication, and audio streaming
2. **Audio Buffer** (`app/audio_buffer.py`): Accumulates audio chunks and detects speech boundaries
3. **Voice Processor** (`app/voice_processor.py`): Orchestrates the STT → LLM → TTS pipeline
4. **Speech Service** (`app/speech_service.py`): Handles OpenAI Whisper STT and TTS
5. **LLM Service** (`app/llm_service.py`): Manages AWS Bedrock Claude interactions with integrated Kooala API tools
6. **Kooala Service** (`app/kooala_service.py`): Direct async integration with Kooala API for sleep/health data
7. **Auth Module** (`app/auth.py`): JWT token validation against Kooala authentication endpoint
8. **Session Manager** (`app/session_manager.py`): Tracks user sessions and conversation history
9. **Main Routes** (`app/main.py`): Health checks, configuration status, and test endpoints

### Client-Server Communication
- Uses Socket.IO for bidirectional real-time communication
- **Authentication Required**: Clients must provide JWT token on connection
- Audio streams from client in base64-encoded chunks
- Server processes complete utterances when silence is detected
- Responses stream back as audio chunks
- **Barge-in Support**: User can interrupt assistant speech by starting to speak, which immediately stops TTS streaming

### Client Implementation
**Web Client** (`static/js/voice_client_streaming.js`): Full-featured web UI with settings panel and authentication
- Real-time WebSocket communication with automatic reconnection
- Push-to-talk and voice activation recording modes  
- Audio visualization and buffering management
- Barge-in support (interrupt assistant by speaking)
- JWT token-based authentication for Kooala integration
- Settings panel for voice, language, and audio configuration

## Development Commands

### Setup
```bash
# Create virtual environment
uv init

# Install dependencies
uv sync

# Copy environment configuration
cp .env.example .env
# Edit .env with your API keys (OpenAI and AWS)
```

### Running the Application
```bash
# Development mode (uses run.py entry point)
uv run run.py

# Production with gunicorn (using threading instead of eventlet)
uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"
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
- `KOOALA_ENABLED`: Enable Kooala API integration (default: false)
- `KOOALA_API_URL`: Kooala API base URL (default: https://kooala.tassoo.uk)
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
- `connect`: Establish connection (requires JWT token in query params or separate auth event after)
- `authorize`: Authenticate with JWT token after connection
- `disconnect`: Clean up on disconnection
- `audio_stream`: Stream audio chunks (includes `isFirstChunk` flag for barge-in detection)
- `stop_recording`: Force process remaining audio
- `text_input`: Send text directly (bypasses STT)
- `get_conversation_history`: Retrieve chat history
- `clear_conversation`: Clear chat history
- `restore_session`: Restore previous session

### Server → Client
- `connected`: Connection acknowledgment with config and user data
- `auth_success`: JWT authentication successful
- `auth_failed`: JWT authentication failed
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
- `server_disconnect`: Server-initiated disconnect with reason
- `ping_flush`: Connection flush ping (internal)

## Session Management
- Sessions are identified by Socket.IO session ID with JWT authentication
- User data from Kooala (including sleep data) is loaded on authentication
- Conversation history is maintained per session
- Rate limiting: 1,800 audio submissions per minute per session
- Automatic session cleanup on disconnect
- Optional session restoration across reconnections

## Testing Considerations
- Mock external services (OpenAI, AWS Bedrock, Kooala) in tests
- Use `socketio.test_client()` for WebSocket testing
- Test audio buffer behavior with various chunk sizes
- Verify rate limiting and error handling
- Test JWT authentication flow

## Kooala API Integration

The application integrates with the Kooala sleep/health platform to provide personalized assistance:

### Key Features
- **Authentication**: JWT token validation via Kooala auth endpoint
- **User Data**: Automatic loading of user profile and sleep data on connection
- **API Tools**: LLM can access Kooala API endpoints for:
  - Sleep quality analysis
  - Sleep goal management
  - Wakeup time recommendations
  - Sleep statistics and insights
  - Smart alarm configuration

### Tool Functions Available to LLM
The LLM has access to various Kooala API functions through AWS Bedrock's tool use capability:
- `get_user_profile`: Get user profile and survey data
- `get_user_survey`: Get user survey results and preferences
- `get_daily_sleep_data`: Get sleep data for a specific date
- `get_monthly_sleep_data`: Get monthly average sleep data and trends
- `get_sound_recommendations`: Get personalized sound recommendations
- `get_hardware_settings`: Get LED color settings for Kooala device
- `update_hardware_settings`: Update LED colors and lighting control
- `disconnect_for_sleep`: Disconnect device for sleep mode

### Configuration
Enable Kooala integration by setting:
```env
KOOALA_ENABLED=true
KOOALA_API_URL=https://kooala.tassoo.uk
```
