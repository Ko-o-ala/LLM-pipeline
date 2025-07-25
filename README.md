# Voice Assistant with Flask

A real-time voice assistant application built with Flask, featuring WebSocket communication, speech-to-text (STT), language model processing (LLM), and text-to-speech (TTS) capabilities.

## Features

- **Real-time Voice Interaction**: WebSocket-based audio streaming for low-latency communication
- **Speech-to-Text**: OpenAI Whisper integration for accurate transcription
- **Language Model**: AWS Bedrock Claude integration for intelligent responses
- **Text-to-Speech**: OpenAI TTS for natural voice synthesis
- **Session Management**: Redis-backed session storage with in-memory fallback
- **Audio Processing**: Advanced audio buffering with silence detection
- **Web Interface**: Interactive UI with push-to-talk and voice activation modes

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                           Flask Application                     │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │                    Flask + Flask-SocketIO                 │  │
│  │  ┌─────────────┐  ┌──────────────┐   ┌─────────────────┐  │  │
│  │  │  WebSocket  │  │   Session    │   │  Audio Buffer   │  │  │
│  │  │  Handler    │  │   Manager    │   │  & Processor    │  │  │
│  │  └──────┬──────┘  └──────┬───────┘   └────────┬────────┘  │  │
│  │         │                │                    │           │  │
│  │  ┌──────▼────────────────▼────────────────────▼────────┐  │  │
│  │  │              Voice Processing Pipeline              │  │  │
│  │  │  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌────────┐  │  │  │
│  │  │  │   STT   │→ │  Claude │→ │   TTS   │→ │ Stream │  │  │  │
│  │  │  └─────────┘  └─────────┘  └─────────┘  └────────┘  │  │  │
│  │  └─────────────────────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

## Requirements

- Python 3.8+
- Redis (optional, for distributed session management)
- AWS Account (for Bedrock)
- OpenAI API Key

## Installation

1. Clone the repository:
   ```bash
   git clone <repository-url>
   cd llm_pipeline
   ```

2. Create a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Copy environment variables:
   ```bash
   cp .env.example .env
   ```

5. Configure your `.env` file with:
   - `OPENAI_API_KEY`: Your OpenAI API key
   - `AWS_ACCESS_KEY_ID`: AWS access key
   - `AWS_SECRET_ACCESS_KEY`: AWS secret key
   - `AWS_REGION`: AWS region (default: ap-northeast-2)
   - Other optional configurations

## Usage

### Development Mode

```bash
python run.py
```

Or using the development script:
```bash
./scripts/local_dev.sh
```

### Production Mode

Using Gunicorn with eventlet:
```bash
gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:5000 "app:create_app('production')"
```

Or using the start script:
```bash
./scripts/start_server.sh
```

### Docker Deployment

```bash
docker build -t voice-assistant .
docker run -p 5000:5000 --env-file .env voice-assistant
```

## Configuration

Key configuration options in `.env`:

| Variable | Description | Default |
|----------|-------------|---------|
| `FLASK_ENV` | Environment mode | development |
| `SECRET_KEY` | Flask secret key | - |
| `BEDROCK_MODEL_ID` | Claude model ID | anthropic.claude-sonnet-4-20250514-v1:0 |
| `OPENAI_TTS_VOICE` | TTS voice selection | alloy |
| `REDIS_ENABLED` | Enable Redis sessions | false |
| `AUDIO_SAMPLE_RATE` | Audio sample rate | 16000 |
| `SILENCE_THRESHOLD` | Silence detection threshold | 500 |

## API Endpoints

### HTTP Endpoints

- `GET /` - Main application interface
- `GET /health` - Health check endpoint
- `GET /config` - Configuration status (development only)

### WebSocket Events

#### Client → Server:
- `connect` - Initialize connection
- `audio_stream` - Stream audio chunks
- `text_input` - Send text directly (bypass STT)
- `get_history` - Retrieve conversation history
- `clear_history` - Clear conversation history

#### Server → Client:
- `connected` - Connection confirmed with config
- `transcription` - STT result
- `llm_response` - Streaming LLM text
- `audio_response` - TTS audio chunks
- `processing_complete` - Pipeline finished
- `error` - Error notifications

## Project Structure

```
llm_pipeline/
├── app/
│   ├── __init__.py            # Flask app factory
│   ├── main.py                # Main routes and blueprints
│   ├── config.py              # Configuration management
│   ├── websocket_handlers.py  # WebSocket event handlers
│   ├── voice_processor.py     # Voice pipeline orchestration
│   ├── audio_buffer.py        # Audio chunk management
│   ├── session_manager.py     # Session state management
│   ├── llm_service.py         # AWS Bedrock integration
│   └── speech_service.py      # OpenAI STT/TTS integration
├── static/
│   ├── css/style.css          # Application styles
│   ├── js/voice_client.js     # Client-side WebSocket logic
│   └── index.html             # Main UI
├── tests/
│   ├── unit/                  # Unit tests
│   └── integration/           # Integration tests
├── scripts/
│   ├── setup_ec2.sh           # EC2 setup script
│   ├── deploy.sh              # Deployment script
│   └── start_server.sh        # Server startup script
├── requirements.txt           # Python dependencies
├── run.py                     # Application entry point
├── nginx.conf                 # Nginx configuration
├── supervisord.conf           # Process management config
└── .env.example               # Environment template
```

## Testing

Run tests with pytest:

```bash
# All tests
pytest

# Unit tests only
pytest tests/unit/

# With coverage
pytest --cov=app tests/
```

## Deployment

### EC2 Deployment

1. Launch an EC2 instance (Ubuntu 20.04+ recommended)
2. Configure security groups for HTTP/HTTPS traffic
3. Run the setup script:
```bash
./scripts/setup_ec2.sh
```

4. Deploy the application:
```bash
./scripts/deploy.sh
```

### Using Supervisor

The application includes a `supervisord.conf` for process management:

```bash
supervisord -c supervisord.conf
```

### Nginx Configuration

For production, use Nginx as a reverse proxy. Configuration included in `nginx.conf`.

## Performance Optimization

- **Audio Chunk Size**: Optimized at 4096 bytes for balance between latency and quality
- **Silence Detection**: 1.5 second threshold to capture complete utterances
- **Connection Pooling**: Reuse AWS and OpenAI connections
- **Response Streaming**: Both LLM and TTS support streaming for lower latency

## Troubleshooting

### Common Issues

1. **WebSocket Connection Failed**
   - Check CORS configuration
   - Ensure WebSocket support in reverse proxy

2. **Audio Not Capturing**
   - Verify browser permissions for microphone
   - Check audio format compatibility

3. **High Latency**
   - Review AWS region selection
   - Consider upgrading to faster TTS model (tts-1-hd)
   - Check network connectivity

### Debug Mode

Enable debug logging:
```bash
export FLASK_DEBUG=True
export LOG_LEVEL=DEBUG
```

## Security Considerations

- Never commit `.env` files or API keys
- Use HTTPS in production
- Implement rate limiting for API endpoints
- Validate and sanitize all user inputs
- Use IAM roles for AWS services when possible

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## License

[Your License Here]

## Acknowledgments

- OpenAI for Whisper and TTS APIs
- AWS Bedrock for Claude LLM
- Flask and Flask-SocketIO communities