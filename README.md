# Voice Assistant WebSocket Application

A real-time voice assistant that enables natural voice conversations through your web browser. The application uses state-of-the-art AI models for speech recognition, language understanding, and speech synthesis.

## Features

- **Real-time Voice Conversations**: Speak naturally and receive voice responses
- **WebSocket Communication**: Low-latency bidirectional streaming
- **Advanced AI Integration**:
  - OpenAI Whisper for speech-to-text
  - AWS Bedrock Claude for intelligent responses
  - OpenAI TTS for natural-sounding speech
- **Session Management**: Maintains conversation context
- **Rate Limiting**: Prevents abuse while ensuring smooth operation
- **Production Ready**: Includes health checks, logging, and error handling

## Prerequisites

- Python 3.11 or higher
- OpenAI API key (for Whisper STT and TTS)
- AWS credentials with Bedrock access (for Claude LLM)
- Redis (optional, for session persistence)
- Modern web browser with WebRTC support

## Quick Start

### 1. Clone the Repository
```bash
git clone <repository-url>
cd llm_pipeline
```

### 2. Set Up Virtual Environment
```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# On Linux/macOS:
source .venv/bin/activate

# On Windows:
.venv\Scripts\activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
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
```

### 5. Run the Application
```bash
# Development mode
python run.py

# The application will start on http://localhost:5000
```

## Usage

1. Open your web browser and navigate to `http://localhost:5000`
2. Allow microphone access when prompted
3. Click "Start Recording" and speak your message
4. The assistant will process your speech and respond with voice
5. Continue the conversation naturally

## Project Structure

```
llm_pipeline/
├── app/                      # Application code
│   ├── __init__.py           # Flask app factory
│   ├── audio_buffer.py       # Audio chunk management
│   ├── config.py             # Configuration classes
│   ├── llm_service.py        # AWS Bedrock Claude integration
│   ├── main.py               # HTTP routes
│   ├── session_manager.py    # User session handling
│   ├── speech_service.py     # OpenAI STT/TTS
│   ├── voice_processor.py    # Voice pipeline orchestration
│   └── websocket_handlers.py # WebSocket event handlers
├── static/                   # Frontend assets
│   ├── css/                  # Stylesheets
│   └── js/                   # JavaScript (voice_client.js)
├── templates/                # HTML templates
├── tests/                    # Test suite
├── .env.example              # Environment template
├── requirements.txt          # Python dependencies
└── run.py                    # Application entry point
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
| `CORS_ORIGINS` | Allowed CORS origins | No | `*` |
| `SESSION_TIMEOUT` | Session expiry in seconds | No | `3600` |
| `MAX_CONVERSATION_LENGTH` | Max conversation history | No | `20` |

### Audio Processing Settings

- **Sample Rate**: 16,000 Hz (required by OpenAI Whisper)
- **Silence Duration**: 1.5 seconds (triggers processing, configurable via `SILENCE_DURATION`)
- **Silence Threshold**: 500 RMS threshold (configurable via `SILENCE_THRESHOLD`)
- **Audio Chunk Size**: 4,096 bytes (configurable via `AUDIO_CHUNK_SIZE`)
- **Rate Limiting**: 1,800 audio submissions per minute per session

## Development

### Running Tests
```bash
# Install test dependencies (if requirements-dev.txt exists)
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
```bash
# Security checks
bandit -r app
safety check

# Pre-commit hooks (if configuration file exists)
pre-commit run --all-files
```

### Production Deployment

For production, use Gunicorn with eventlet:
```bash
gunicorn -k eventlet -w 1 -b 0.0.0.0:5000 "app:create_app()"
```

**Note**: Only one worker (`-w 1`) is recommended due to WebSocket handling.

## API Endpoints

### HTTP Endpoints
- `GET /` - Main application interface
- `GET /health` - Health check endpoint
- `GET /config/status` - Configuration status (dev only)

### WebSocket Events

#### Client → Server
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

#### Server → Client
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
- Use environment variables for sensitive configuration
- Enable CORS restrictions in production
- Implement proper authentication for production use
- Regular dependency updates recommended