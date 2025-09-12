# Voice Assistant WebSocket Application

A real-time voice assistant that enables natural voice conversations through your web browser. The application uses state-of-the-art AI models for speech recognition, language understanding, and speech synthesis.

## Features

- **Real-time Voice Conversations**: Speak naturally and receive voice responses
- **WebSocket Communication**: Low-latency bidirectional streaming
- **Advanced AI Integration**:
  - OpenAI Whisper for speech-to-text
  - AWS Bedrock Claude for intelligent responses with tool integration
  - OpenAI TTS for natural-sounding speech
- **Kooala Platform Integration**: JWT-based authentication and sleep/health data access
- **Barge-in Support**: User can interrupt assistant speech by speaking
- **Session Management**: Maintains conversation context
- **Rate Limiting**: Prevents abuse while ensuring smooth operation
- **Production Ready**: Includes health checks, logging, and error handling

## Prerequisites

- Python 3.12 or higher
- OpenAI API key (for Whisper STT and TTS)
- AWS credentials with Bedrock access (for Claude LLM)
- JWT token from Kooala platform (for authentication, optional)
- Redis (optional, for session persistence)
- Modern web browser with WebRTC support

## Quick Start

### 1. Clone the Repository
```bash
git clone <repository-url>
cd llm_pipeline
```

### 2. Install uv (Fast Python Package Manager)
```bash
# On macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# On Windows
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

# Or via pip
pip install uv
```

### 3. Install Dependencies
```bash
# uv automatically creates virtual environment and installs dependencies
uv sync
```

### 4. Configure Environment
```bash
# Copy the example environment file
cp .env.example .env

# Edit .env and add your API keys:
# - OPENAI_API_KEY=your-openai-api-key
# - AWS_ACCESS_KEY_ID=your-aws-access-key
# - AWS_SECRET_ACCESS_KEY=your-aws-secret-key
# - AWS_REGION=us-east-1 (or your preferred region)

# Or contact tasoo for pre-configured environment file
```

### 5. Run the Application
```bash
# Development mode
uv run run.py

# Production mode (using Gunicorn)
uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"

# The application will start on http://localhost:5000
```

## Usage

1. Connect your application to a url served over HTTPS (e.g., via ngrok, cloudflare tunnel, etc)
   2. It needs to be served over HTTPS for microphone access
2. Allow microphone access when prompted
3. Click "Start Recording" and speak your message
4. The assistant will process your speech and respond with voice
5. Continue the conversation naturally

## Project Structure

```
llm_pipeline/
├── app/                          # Application code
│   ├── __init__.py               # Flask app factory & logging setup
│   ├── audio_buffer.py           # Audio chunk management & silence detection
│   ├── auth.py                   # JWT token validation for Kooala platform
│   ├── config.py                 # Configuration management (env vars, settings)
│   ├── kooala_service.py         # Kooala API integration (auth, health data)
│   ├── llm_service.py            # AWS Bedrock Claude integration with tools
│   ├── main.py                   # HTTP routes (health checks, status)
│   ├── session_manager.py        # User session & conversation tracking
│   ├── speech_service.py         # OpenAI STT/TTS integration
│   ├── voice_processor.py        # Voice pipeline orchestration (STT→LLM→TTS)
│   └── websocket_handlers.py     # WebSocket event handlers & rate limiting
├── static/                       # Frontend assets
│   ├── css/
│   │   └── style.css             # Web interface styling
│   └── js/
│       ├── audio_buffer_manager.js   # Client-side audio buffering
│       ├── socket.io.js              # Socket.IO client library
│       └── voice_client_streaming.js # Main WebSocket client & UI
├── templates/
│   └── index.html                # Web interface HTML
├── tests/                        # Test suite
│   ├── conftest.py              # Test configuration & fixtures
│   ├── integration/             # Integration tests
│   └── unit/                    # Unit tests
├── .env.example                  # Environment variables template
├── pyproject.toml               # uv project configuration
├── requirements.txt             # Python dependencies
├── uv.lock                      # Dependency lock file
└── run.py                       # Development server entry point
```

## Configuration

### Key Environment Variables

| Variable | Description | Required | Default |
|----------|-------------|----------|---------|
| `OPENAI_API_KEY` | OpenAI API key for STT/TTS | Yes | - |
| `AWS_ACCESS_KEY_ID` | AWS access key for Bedrock | Yes | - |
| `AWS_SECRET_ACCESS_KEY` | AWS secret key | Yes | - |
| `AWS_REGION` | AWS region for general services | No | `ap-northeast-2` |
| `LLM_AWS_REGION` | AWS region for Bedrock LLM | No | `us-east-1` |
| `BEDROCK_MODEL_ID` | Claude model identifier | No | `us.anthropic.claude-sonnet-4-20250514-v1:0` |
| `BEDROCK_MAX_TOKENS` | Maximum response tokens | No | `1024` |
| `BEDROCK_TEMPERATURE` | LLM creativity (0.0-1.0) | No | `0.7` |
| `OPENAI_TTS_MODEL` | TTS model (tts-1 or tts-1-hd) | No | `tts-1` |
| `OPENAI_TTS_VOICE` | TTS voice selection | No | `alloy` |
| `OPENAI_WHISPER_MODEL` | STT model | No | `whisper-1` |
| `REDIS_ENABLED` | Enable Redis for sessions | No | `false` |
| `REDIS_URL` | Redis connection URL | No | `redis://localhost:6379` |
| `FLASK_ENV` | Environment (development/production) | No | `development` |
| `KOOALA_ENABLED` | Enable Kooala API integration | No | `false` |
| `KOOALA_API_URL` | Kooala API base URL | No | `https://kooala.tassoo.uk` |
| `CORS_ORIGINS` | Allowed CORS origins | No | `*` |
| `SESSION_TIMEOUT` | Session expiry in seconds | No | `3600` |
| `MAX_CONVERSATION_LENGTH` | Max conversation history | No | `20` |

### Audio Processing Settings

- **Sample Rate**: 16,000 Hz (required by OpenAI Whisper)
- **Silence Duration**: 1.5 seconds (triggers processing, configurable via `SILENCE_DURATION`)
- **Silence Threshold**: 500 RMS threshold (configurable via `SILENCE_THRESHOLD`)
- **Audio Chunk Size**: 4,096 bytes (configurable via `AUDIO_CHUNK_SIZE`)
- **Rate Limiting**: 1,800 audio submissions per minute per session

## Kooala Platform Integration

This application integrates with the Kooala sleep/health platform to provide personalized voice assistance for sleep and wellness management.

### Key Features

- **JWT Authentication**: Secure user authentication via Kooala platform tokens
- **Personalized Responses**: Access to user's sleep data, goals, and preferences
- **Sleep Analytics**: AI can analyze sleep patterns and provide insights
- **Smart Alarms**: Configure and manage sleep-optimized wake times
- **Health Tracking**: Integration with comprehensive sleep/health metrics

### Available AI Tools

The Claude LLM has access to these Kooala API functions:

- `get_user_profile`: Get user profile and survey data
- `get_user_survey`: Get user survey results and preferences
- `get_daily_sleep_data`: Get sleep data for a specific date
- `get_monthly_sleep_data`: Get monthly average sleep data and trends
- `get_sound_recommendations`: Get personalized sound recommendations
- `get_hardware_settings`: Get LED color settings for Kooala device
- `update_hardware_settings`: Update LED colors and lighting control
- `disconnect_for_sleep`: Disconnect device for sleep mode

### Setup for Kooala Integration

1. **Enable Integration**
   ```bash
   # In your .env file
   KOOALA_ENABLED=true
   KOOALA_API_URL=https://kooala.tassoo.uk
   ```

2. **Authentication**
   - Obtain JWT token from Kooala platform
   - Client connects with token in auth parameter: `?jwt=your-token-here`
   - Server validates token against Kooala authentication endpoint

3. **Usage**
   - Users can ask about their sleep patterns, goals, and receive personalized advice
   - AI assistant has context about user's sleep history and preferences
   - Conversations can include setting alarms and reviewing sleep analytics

### Production Deployment

For production, use Gunicorn with gthread worker class:
```bash
# Production deployment
uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"
```

**Note**: 
- Use `gthread` worker class for better performance with this application and dropped eventlet due to stability issues.
- Only one worker (`--workers 1`) is recommended due to WebSocket handling 
- Threading is used instead of eventlet for improved stability

## API Endpoints

### HTTP Endpoints
- `GET /` - Main application interface
- `GET /health` - Health check endpoint
- `GET /config/status` - Configuration status (dev only)

### WebSocket Events

#### Client → Server
- `connect`: Establish connection
- `authorize`: Authenticate with JWT token after connection
- `disconnect`: Clean up on disconnection
- `audio_stream`: Stream audio chunks (includes `isFirstChunk` flag for barge-in detection)
- `stop_recording`: Force process remaining audio
- `text_input`: Send text directly (bypasses STT)
- `get_conversation_history`: Retrieve chat history
- `clear_conversation`: Clear chat history
- `restore_session`: Restore previous session

#### Server → Client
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

## Troubleshooting

### Common Issues

1. **"No audio data received"**
   - Check microphone permissions
   - Verify browser supports WebRTC
   - Check console for JavaScript errors

2. **"Rate limit exceeded"**
   - Wait a moment before sending more audio
   - Default: 1,800 audio submissions per minute per session

3. **Connection drops**
   - Check network stability
   - Verify WebSocket support
   - Review server logs for errors

4. **No speech detected**
   - Speak clearly and close to microphone
   - Check audio levels
   - Adjust silence threshold in config

### Logs

Logs are written to:
- Console output (development)
- `app_debug.log` file
- Structured JSON logs (production)

## Security Considerations

- API keys should never be committed to version control
- Use environment variables (.env) for sensitive configuration
- Enable CORS restrictions in production
- Implement proper authentication for production use
- Regular dependency updates recommended