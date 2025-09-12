# Contributing Guide: Real-Time Voice Assistant

## 🎯 Target Audience

This guide is designed for backend developers who are **comfortable with Python** but new to:
- Flask web framework
- WebSocket technology 
- Socket.IO library
- Real-time web applications
- Audio streaming architectures

We'll explain these concepts thoroughly with practical examples from this codebase.

## Table of Contents

1. [Understanding Real-Time Web Applications](#understanding-real-time-web-applications)
2. [Flask Framework Deep Dive](#flask-framework-deep-dive)
3. [WebSocket Technology Explained](#websocket-technology-explained)
4. [Socket.IO Library Guide](#socketio-library-guide)
5. [Application Architecture Patterns](#application-architecture-patterns)
6. [Audio Processing Pipeline](#audio-processing-pipeline)
7. [Authentication in WebSocket Apps](#authentication-in-websocket-apps)
8. [Development Environment Setup](#development-environment-setup)
9. [Code Walkthrough by Feature](#code-walkthrough-by-feature)
10. [Testing Real-Time Applications](#testing-real-time-applications)
11. [Debugging WebSocket Applications](#debugging-websocket-applications)
12. [Performance Considerations](#performance-considerations)
13. [Common Patterns and Best Practices](#common-patterns-and-best-practices)

---

## Understanding Real-Time Web Applications

### Traditional Web Applications vs Real-Time Applications

**Traditional HTTP Request-Response:**
```
Client                    Server
  |                         |
  |---- HTTP Request ------>|
  |                         | (Process request)
  |<---- HTTP Response -----|
  |                         |
```

**Real-Time WebSocket Communication:**
```
Client                    Server
  |                         |
  |---- WebSocket Upgrade -->|
  |<---- Connection Established
  |                         |
  |<---> Bidirectional ---->|
  |<---> Messages       --->|
  |<---> Anytime       --->|
```

### Why Real-Time Matters for Voice Applications

**Voice Assistant Requirements:**
- **Low Latency**: User speaks → Response in <2 seconds
- **Streaming**: Audio sent in chunks, not as complete file
- **Bidirectional**: User can interrupt assistant (barge-in)
- **Persistent Connection**: Avoid connection overhead for each audio chunk

**HTTP Limitations:**
```python
# This would be terrible for voice:
def handle_audio_http():
    # User must wait for complete recording
    full_audio = request.files['audio']  # Large file upload
    transcription = speech_to_text(full_audio)  # Wait for complete processing
    response = ai_process(transcription)  # More waiting
    tts_audio = text_to_speech(response)  # Even more waiting
    return tts_audio  # Finally return after 10+ seconds
```

**WebSocket Solution:**
```python
# Real-time streaming approach:
@socketio.on('audio_stream')
def handle_audio_chunk(data):
    # Process small chunks immediately
    audio_chunk = data['chunk']
    buffer.add_chunk(audio_chunk)
    
    if buffer.has_complete_utterance():
        # Process immediately without waiting for more
        process_complete_audio_async()
        # Response streams back as it's generated
```

---

## Flask Framework Deep Dive

### Understanding Flask Architecture

Flask follows a **microframework philosophy** - it provides core functionality and lets you add components as needed.

#### Flask Application Factory Pattern

Our app uses the **Application Factory Pattern** for better organization and testing:

```python
# app/__init__.py
def create_app(config_name='development'):
    """Factory function to create Flask application."""
    app = Flask(__name__)
    
    # Load configuration
    app.config.from_object(config[config_name])
    
    # Initialize extensions
    socketio.init_app(app)
    
    # Register blueprints (route groups)
    from app.main import main as main_blueprint
    app.register_blueprint(main_blueprint)
    
    return app
```

**Why Factory Pattern?**
- **Testing**: Create isolated app instances with test config
- **Multiple Environments**: Different configs for dev/prod/test
- **Extensions**: Initialize third-party libraries properly
- **Modular**: Separate concerns into blueprints

#### Flask Application Context

Flask uses **contexts** to manage request-specific data:

```python
# Flask contexts explained:

# 1. Application Context - App-level data
with app.app_context():
    current_app.config['SECRET_KEY']  # Access app config
    
# 2. Request Context - Request-specific data  
@app.route('/api/data')
def handle_request():
    request.json         # Current request data
    session['user_id']   # User session
    g.user              # Request-local storage

# 3. In our WebSocket handlers:
@socketio.on('audio_stream')
def handle_audio(data):
    # We're in a WebSocket context, not HTTP request context
    # Access app config differently:
    config = current_app.config
    # No request.json or session available here!
```

#### Configuration Management

Our `app/config.py` demonstrates Flask configuration best practices:

```python
class Config:
    """Base configuration class."""
    # Environment variables with defaults
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-secret-key')
    
    # Type conversion for environment variables
    AUDIO_SAMPLE_RATE = int(os.getenv('AUDIO_SAMPLE_RATE', 16000))
    DEBUG = os.getenv('FLASK_DEBUG', 'False').lower() == 'true'

class DevelopmentConfig(Config):
    DEBUG = True
    
class ProductionConfig(Config):
    DEBUG = False

# Configuration registry
config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig
}
```

**Key Concepts:**
- **Environment Variables**: Keep secrets out of code
- **Type Conversion**: Environment vars are always strings
- **Inheritance**: Share common config, override specifics
- **Validation**: Check required configs on startup

---

## WebSocket Technology Explained

### HTTP vs WebSocket Protocol Comparison

**HTTP Characteristics:**
- **Stateless**: Each request is independent
- **Request-Response**: Client always initiates
- **Overhead**: Headers sent with every request
- **Connection**: Opens and closes for each request

**WebSocket Characteristics:**
- **Stateful**: Persistent connection
- **Bidirectional**: Either side can send messages
- **Low Overhead**: Minimal framing after handshake
- **Connection**: Stays open until explicitly closed

### WebSocket Connection Lifecycle

```python
# 1. HTTP Upgrade Handshake
"""
Client sends:
GET /socket.io/ HTTP/1.1
Connection: Upgrade
Upgrade: websocket
Sec-WebSocket-Key: x3JJHMbDL1EzLkh9GBhXDw==

Server responds:
HTTP/1.1 101 Switching Protocols
Connection: Upgrade
Upgrade: websocket
Sec-WebSocket-Accept: HSmrc0sMlYUkAGmm5OPpG2HaGWk=
"""

# 2. Connection Established - Both sides can now send messages

# 3. Message Exchange
@socketio.on('connect')
def handle_connect():
    # Connection established
    emit('connected', {'status': 'ready'})

@socketio.on('disconnect') 
def handle_disconnect():
    # Connection closed - cleanup resources
    cleanup_user_session()
```

### WebSocket vs HTTP for Different Use Cases

**Use HTTP When:**
- Simple request-response operations
- RESTful APIs  
- File downloads/uploads
- SEO-friendly pages

**Use WebSocket When:**
- Real-time updates (chat, gaming, live data)
- Bidirectional communication
- Low-latency requirements
- Streaming data (audio, video)

### Raw WebSocket vs Socket.IO

**Raw WebSocket:**
```javascript
// Browser - Raw WebSocket
const ws = new WebSocket('ws://localhost:5000/ws');
ws.onmessage = (event) => {
    const data = JSON.parse(event.data);  // Manual parsing
    handleMessage(data);
};
ws.send(JSON.stringify({type: 'audio', data: chunk}));
```

**Socket.IO (What We Use):**
```javascript
// Browser - Socket.IO
const socket = io('http://localhost:5000');
socket.on('audio_response', (data) => {
    // Automatic parsing, type safety
    handleAudioResponse(data);
});
socket.emit('audio_stream', {chunk: audioData, sessionId: 'abc123'});
```

**Socket.IO Advantages:**
- **Fallback**: Falls back to polling if WebSocket unavailable
- **Rooms/Namespaces**: Organize connections logically
- **Events**: Named events instead of raw messages
- **Automatic Reconnection**: Handles connection drops
- **Binary Support**: Handles binary data gracefully

---

## Socket.IO Library Guide

### Socket.IO Concepts

#### Events and Event Handlers

Socket.IO uses **named events** instead of raw message passing:

```python
# app/websocket_handlers.py

@socketio.on('connect')
def handle_connect():
    """Called when client establishes WebSocket connection."""
    print(f"Client {request.sid} connected")
    
@socketio.on('audio_stream') 
def handle_audio(data):
    """Called when client sends 'audio_stream' event."""
    audio_chunk = data.get('chunk')
    session_id = request.sid  # Socket.IO session ID
    
    # Process audio chunk
    process_audio_chunk(audio_chunk, session_id)

# Emit events to client
def send_transcription(text, session_id):
    socketio.emit('transcription', {'text': text}, room=session_id)
```

#### Rooms and Namespaces

**Rooms**: Group connections logically
```python
# Join user to their personal room
@socketio.on('connect')
def handle_connect():
    user_id = authenticate_user()
    join_room(f"user_{user_id}")
    
# Send message to specific user
def notify_user(user_id, message):
    socketio.emit('notification', message, room=f"user_{user_id}")

# Broadcast to all users in a room
def broadcast_system_status(status):
    socketio.emit('system_status', status, room='admin_room')
```

**Namespaces**: Separate application concerns
```python
# Different namespaces for different features
socketio = SocketIO(app, cors_allowed_origins="*")

# Main voice chat namespace (default)
@socketio.on('audio_stream', namespace='/')
def handle_audio(data):
    pass

# Admin monitoring namespace  
@socketio.on('get_stats', namespace='/admin')
def handle_admin_stats():
    pass
```

#### Client-Server Event Flow

Our application's event flow:

![diagram](pictures/client-server_event_flow.png)

```mermaid
sequenceDiagram
    participant Client
    participant Server
    participant OpenAI
    participant AWS
    
    Client->>Server: connect (with JWT)
    Server->>Client: connected (auth success)
    
    Client->>Server: audio_stream (chunk)
    Server->>Client: audio_received (ack)
    
    Server->>OpenAI: Whisper STT API
    OpenAI->>Server: transcription
    Server->>Client: transcription (text)
    
    Server->>AWS: Bedrock LLM API  
    AWS->>Server: AI response
    Server->>Client: assistant_response (text)
    
    Server->>OpenAI: TTS API
    OpenAI->>Server: audio data
    Server->>Client: audio_response (chunks)
```

### Socket.IO Error Handling

**Connection Errors:**
```python
@socketio.on_error_default
def default_error_handler(e):
    """Handle any unhandled Socket.IO errors."""
    logger.error(f"Socket.IO error: {e}", exc_info=True)
    emit('error', {'message': 'Server error occurred'})

@socketio.on('connect_error')
def handle_connect_error():
    """Handle connection failures."""
    logger.error(f"Failed to connect client {request.sid}")
    return False  # Reject connection
```

**Event-Specific Error Handling:**
```python
@socketio.on('audio_stream')
def handle_audio(data):
    try:
        # Validate input
        if 'chunk' not in data:
            emit('error', {'error': 'Missing audio chunk'})
            return
            
        # Process audio
        result = process_audio_chunk(data['chunk'])
        emit('audio_received', {'status': 'processed'})
        
    except ValidationError as e:
        emit('error', {'error': f'Invalid audio data: {e}'})
    except Exception as e:
        logger.error(f"Audio processing failed: {e}", exc_info=True)
        emit('error', {'error': 'Audio processing failed'})
```

---

## Application Architecture Patterns

### Service Layer Pattern

Our application uses a **Service Layer** to separate business logic from web handling:

```python
# app/websocket_handlers.py - Web Layer (thin)
@socketio.on('audio_stream')
def handle_audio_stream(data):
    """Web layer - handle WebSocket events."""
    # Minimal logic - just coordination
    session = session_manager.get_session(request.sid)
    voice_processor.process_audio_chunk(data['chunk'], session)

# app/voice_processor.py - Service Layer (thick)  
class VoiceProcessor:
    """Business logic for voice processing pipeline."""
    
    def process_audio_chunk(self, chunk: bytes, session: Session):
        """Core business logic."""
        # Complex processing logic here
        buffer = session.audio_buffer
        buffer.add_chunk(chunk)
        
        if buffer.has_complete_utterance():
            self._process_complete_audio(buffer.get_audio(), session)
```

**Benefits:**
- **Testability**: Test business logic without WebSocket complexity
- **Reusability**: Same logic works for HTTP, WebSocket, CLI, etc.
- **Separation**: Web concerns vs business concerns
- **Maintainability**: Changes to business logic don't affect web layer

### Dependency Injection Pattern

We use constructor injection for better testing and flexibility:

```python
# app/voice_processor.py
class VoiceProcessor:
    def __init__(self, 
                 speech_service: SpeechService,
                 llm_service: LLMService,
                 session_manager: SessionManager):
        self.speech_service = speech_service
        self.llm_service = llm_service  
        self.session_manager = session_manager

# app/__init__.py - Wire dependencies
def create_app():
    app = Flask(__name__)
    
    # Create services
    speech_service = SpeechService(config.OPENAI_API_KEY)
    llm_service = LLMService(config.AWS_CREDENTIALS)
    session_manager = SessionManager()
    
    # Inject dependencies
    voice_processor = VoiceProcessor(
        speech_service, llm_service, session_manager
    )
    
    return app
```

### Observer Pattern for Real-Time Updates

Real-time applications need to notify multiple listeners of events:

```python
# app/voice_processor.py
class VoiceProcessor:
    def __init__(self):
        self.listeners = []
    
    def add_listener(self, listener):
        self.listeners.append(listener)
    
    def _notify_transcription(self, text: str, session_id: str):
        """Notify all listeners of transcription."""
        for listener in self.listeners:
            listener.on_transcription(text, session_id)

# app/websocket_handlers.py
class WebSocketListener:
    def on_transcription(self, text: str, session_id: str):
        """Send transcription to client via WebSocket."""
        socketio.emit('transcription', {'text': text}, room=session_id)
    
    def on_audio_response(self, audio: bytes, session_id: str):
        """Stream audio back to client."""
        socketio.emit('audio_response', {'chunk': audio}, room=session_id)
```

### Async/Await Patterns

Real-time applications heavily use asynchronous programming:

```python
# app/voice_processor.py
class VoiceProcessor:
    async def process_audio_async(self, audio: bytes, session: Session):
        """Async processing pipeline."""
        try:
            # Step 1: Speech-to-text (I/O bound)
            transcription = await self.speech_service.transcribe_async(audio)
            self._notify_transcription(transcription, session.id)
            
            # Step 2: LLM processing (I/O bound)
            response = await self.llm_service.generate_response_async(
                transcription, session.context
            )
            self._notify_response(response, session.id)
            
            # Step 3: Text-to-speech (I/O bound)
            audio_response = await self.speech_service.synthesize_async(response)
            self._notify_audio_response(audio_response, session.id)
            
        except Exception as e:
            self._notify_error(str(e), session.id)

# app/websocket_handlers.py  
@socketio.on('audio_stream')
def handle_audio(data):
    """WebSocket handler - bridge sync and async."""
    # WebSocket handlers are sync, so we need to bridge to async
    asyncio.create_task(
        voice_processor.process_audio_async(data['chunk'], session)
    )
```

---

## Audio Processing Pipeline

### Understanding Audio Streaming

**Traditional Audio Processing:**
```python
# Bad: Wait for complete audio file
def process_complete_audio(audio_file):
    transcription = stt_service.transcribe(audio_file)  # 5+ seconds
    response = llm_service.process(transcription)       # 3+ seconds  
    speech = tts_service.synthesize(response)           # 2+ seconds
    return speech  # Total: 10+ seconds delay
```

**Streaming Audio Processing:**
```python
# Good: Process chunks as they arrive
class AudioBuffer:
    def add_chunk(self, chunk: bytes):
        self.buffer += chunk
        
        # Voice Activity Detection
        if self._detect_speech_end():
            self._process_accumulated_audio()
            self.buffer = b''  # Reset for next utterance
```

### Voice Activity Detection (VAD)

Our `app/audio_buffer.py` implements sophisticated VAD:

```python
class AudioBuffer:
    def __init__(self, silence_threshold=500, silence_duration=1.5):
        self.silence_threshold = silence_threshold  # RMS threshold
        self.silence_duration = silence_duration    # Seconds of silence
        self.silence_start = None
        
    def add_chunk(self, chunk: bytes):
        """Add audio chunk and check for speech boundaries."""
        # Calculate volume level (RMS)
        rms = self._calculate_rms(chunk)
        
        if rms < self.silence_threshold:
            # Silence detected
            if self.silence_start is None:
                self.silence_start = time.time()
            elif time.time() - self.silence_start > self.silence_duration:
                # Enough silence - end of utterance
                return self._finalize_utterance()
        else:
            # Speech detected - reset silence timer
            self.silence_start = None
            
    def _calculate_rms(self, audio_chunk: bytes) -> float:
        """Calculate Root Mean Square (volume level)."""
        # Convert bytes to numpy array
        audio_array = np.frombuffer(audio_chunk, dtype=np.int16)
        return np.sqrt(np.mean(audio_array**2))
```

### Audio Format Handling

**Browser Audio Formats:**
- **WebM**: Modern browsers default format
- **MP3**: Older browser compatibility  
- **WAV**: Uncompressed, large files
- **Opus**: Best compression for voice

**Our Processing Chain:**
```python
# app/speech_service.py
class SpeechService:
    def prepare_audio_for_whisper(self, webm_audio: bytes) -> bytes:
        """Convert WebM to format Whisper expects."""
        # Use pydub for format conversion
        audio = AudioSegment.from_file(
            io.BytesIO(webm_audio), format="webm"
        )
        
        # Convert to WAV format for Whisper
        wav_buffer = io.BytesIO()
        audio.export(wav_buffer, format="wav", 
                    parameters=["-ac", "1", "-ar", "16000"])  # Mono, 16kHz
        return wav_buffer.getvalue()
```

### Barge-in Support Implementation

**Barge-in**: User can interrupt assistant by speaking

```python
# app/websocket_handlers.py
@socketio.on('audio_stream')  
def handle_audio_stream(data):
    """Handle incoming audio with barge-in detection."""
    is_first_chunk = data.get('isFirstChunk', False)
    
    if is_first_chunk:
        # User started speaking - interrupt any ongoing TTS
        session = session_manager.get_session(request.sid)
        session.interrupt_assistant()
        
        # Stop any ongoing audio playback  
        socketio.emit('stop_audio_playback', room=request.sid)
    
    # Continue processing audio chunk
    process_audio_chunk(data['chunk'])

# app/session_manager.py
class Session:
    def interrupt_assistant(self):
        """Stop any ongoing assistant speech generation."""
        if self.tts_task:
            self.tts_task.cancel()  # Cancel async TTS task
            self.tts_task = None
            
        self.is_assistant_speaking = False
```

---

## Authentication in WebSocket Apps

### JWT with WebSocket Challenges

**HTTP Authentication** (simple):
```python
@app.route('/api/data')
@requires_auth  # Decorator can read Authorization header
def get_data():
    return jsonify(data)
```

**WebSocket Authentication** (complex):
```python
# WebSocket doesn't have headers like HTTP
# Must authenticate during connection or first message

@socketio.on('connect')
def handle_connect(auth):
    """Authenticate during connection."""
    token = auth.get('token') if auth else None
    
    if not token:
        # Try query parameters
        token = request.args.get('jwt')
    
    if not validate_jwt(token):
        return False  # Reject connection
    
    # Store user info in session
    session['user_id'] = get_user_from_token(token)
    session['authenticated'] = True
```

### Two-Phase Authentication Pattern

Our app uses **two-phase authentication**:

```python
# Phase 1: Connect without authentication
@socketio.on('connect')
def handle_connect():
    """Allow connection, but require auth before use."""
    session['authenticated'] = False
    emit('connected', {'auth_required': True})

# Phase 2: Authenticate after connection
@socketio.on('authorize')
def handle_authorize(data):
    """Authenticate user with JWT token."""
    token = data.get('token')
    
    try:
        user_data = validate_jwt_token(token)
        session['user_id'] = user_data['user_id'] 
        session['authenticated'] = True
        
        emit('auth_success', {'user': user_data})
        
    except AuthenticationError:
        emit('auth_failed', {'error': 'Invalid token'})

# Protected event handlers
@socketio.on('audio_stream')
def handle_audio(data):
    """Require authentication for audio processing."""
    if not session.get('authenticated'):
        emit('error', {'error': 'Authentication required'})
        return
        
    # Process audio for authenticated user
    process_audio_stream(data)
```

### Session Management Across Reconnections

WebSocket connections can drop and reconnect:

```python
# app/session_manager.py
class SessionManager:
    def __init__(self):
        self.sessions = {}  # socket_id -> Session
        self.user_sessions = {}  # user_id -> Session (persistent)
    
    def create_session(self, socket_id: str, user_id: str) -> Session:
        """Create or restore user session."""
        # Check if user has existing session
        if user_id in self.user_sessions:
            # Restore existing session with new socket
            session = self.user_sessions[user_id]
            session.socket_id = socket_id
            self.sessions[socket_id] = session
            return session
        
        # Create new session
        session = Session(socket_id, user_id)
        self.sessions[socket_id] = session
        self.user_sessions[user_id] = session
        return session

# Client-side session restoration
socket.on('connect', () => {
    if (localStorage.getItem('session_id')) {
        // Try to restore previous session
        socket.emit('restore_session', {
            session_id: localStorage.getItem('session_id')
        });
    }
});
```

---

## Development Environment Setup

### Understanding uv Package Manager

**uv** is a modern Python package manager that's much faster than pip:

```bash
# Traditional pip workflow:
python -m venv venv
source venv/bin/activate  # or venv\Scripts\activate on Windows
pip install -r requirements.txt

# uv workflow (much simpler):
uv sync  # Creates venv + installs dependencies automatically
```

**uv Features:**
- **Fast**: Rust-based, 10-100x faster than pip
- **Lock Files**: `uv.lock` ensures reproducible installs
- **Resolution**: Better dependency conflict resolution
- **Project Management**: Handles virtual envs automatically

### Project Structure Deep Dive

```
llm_pipeline/
├── app/                          # Main application package
│   ├── __init__.py              # Application factory + Flask setup
│   ├── config.py                # Configuration classes (dev/prod/test)
│   ├── main.py                  # HTTP routes (health, status endpoints)
│   │
│   ├── websocket_handlers.py    # WebSocket event handlers  
│   │   ├── @socketio.on('connect')     # Connection management
│   │   ├── @socketio.on('audio_stream') # Audio chunk handling
│   │   └── @socketio.on('disconnect')  # Cleanup
│   │
│   ├── voice_processor.py       # Business logic coordinator
│   │   ├── process_audio()      # Main processing pipeline
│   │   └── async orchestration  # Coordinates STT→LLM→TTS
│   │
│   ├── speech_service.py        # OpenAI API integration
│   │   ├── transcribe_audio()   # Whisper STT
│   │   ├── synthesize_speech()  # OpenAI TTS
│   │   └── audio format handling
│   │
│   ├── llm_service.py          # AWS Bedrock integration
│   │   ├── generate_response()  # Claude LLM
│   │   ├── tool_calling()       # Kooala API tools
│   │   └── context management
│   │
│   ├── kooala_service.py       # Domain-specific API
│   │   ├── authenticate()       # JWT validation
│   │   ├── get_user_data()      # Health data retrieval
│   │   └── API tool functions
│   │
│   ├── audio_buffer.py         # Audio stream management
│   │   ├── Voice Activity Detection (VAD)
│   │   ├── Silence detection
│   │   └── Audio buffering
│   │
│   ├── session_manager.py      # User session tracking
│   │   ├── Session lifecycle
│   │   ├── Conversation history
│   │   └── Rate limiting
│   │
│   └── auth.py                 # Authentication utilities
│       ├── JWT token validation
│       └── User authorization
│
├── static/js/                   # Frontend JavaScript
│   ├── voice_client_streaming.js    # Main client application
│   │   ├── WebRTC audio capture
│   │   ├── Socket.IO client
│   │   ├── Audio playback
│   │   └── UI state management
│   │
│   ├── audio_buffer_manager.js      # Client-side audio buffering
│   │   ├── Audio chunk management
│   │   ├── Recording state
│   │   └── Format conversion
│   │
│   └── socket.io.js                 # Socket.IO client library
│
├── templates/index.html         # Web interface
├── tests/                       # Test suite
│   ├── unit/                   # Component tests
│   ├── integration/            # End-to-end tests  
│   └── conftest.py            # Test configuration
│
├── pyproject.toml              # uv project configuration
├── uv.lock                     # Dependency lock file
├── requirements.txt            # pip compatibility
└── run.py                      # Development server entry
```

### Environment Configuration Explained

Our `app/config.py` shows Flask configuration patterns:

```python
class Config:
    """Base configuration with environment variable loading."""
    
    # Flask core settings
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-secret-key')
    DEBUG = os.getenv('FLASK_DEBUG', 'False').lower() == 'true'
    
    # External API credentials
    OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')  # Required
    AWS_ACCESS_KEY_ID = os.getenv('AWS_ACCESS_KEY_ID')  # Required
    AWS_SECRET_ACCESS_KEY = os.getenv('AWS_SECRET_ACCESS_KEY')  # Required
    
    # Audio processing settings
    AUDIO_SAMPLE_RATE = int(os.getenv('AUDIO_SAMPLE_RATE', 16000))
    SILENCE_THRESHOLD = int(os.getenv('SILENCE_THRESHOLD', 500))
    
    @classmethod
    def validate(cls):
        """Validate required configuration on startup."""
        required_vars = ['OPENAI_API_KEY', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY']
        missing = [var for var in required_vars if not getattr(cls, var)]
        if missing:
            raise EnvironmentError(f"Missing required environment variables: {missing}")

class DevelopmentConfig(Config):
    DEBUG = True
    # More verbose logging, debug features enabled
    
class ProductionConfig(Config):  
    DEBUG = False
    # Security headers, performance optimizations
```

### Development Workflow

#### 1. Setup Development Environment

```bash
# Clone and setup
git clone <repository-url>
cd llm_pipeline

# Install uv if needed
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create environment and install dependencies  
uv sync

# Configure environment variables
cp .env.example .env
# Edit .env with your API keys
```

#### 2. Development Server Options

```bash
# Option 1: Direct Python (development)
uv run python run.py
# - Auto-reload on code changes
# - Debug mode enabled
# - Single-threaded

# Option 2: Gunicorn (production-like)
uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"
# - Multi-threaded
# - Production WSGI server
# - Better performance testing
```

---

## Code Walkthrough by Feature

### Feature: Audio Stream Processing

Let's trace how an audio chunk flows through the system:

#### 1. Client Sends Audio

```javascript
// static/js/voice_client_streaming.js
class VoiceClient {
    startRecording() {
        this.mediaRecorder.ondataavailable = (event) => {
            if (event.data.size > 0) {
                // Convert audio to base64 for transmission
                const reader = new FileReader();
                reader.onload = () => {
                    this.socket.emit('audio_stream', {
                        chunk: reader.result,
                        isFirstChunk: this.isFirstChunk,
                        sessionId: this.sessionId
                    });
                    this.isFirstChunk = false;
                };
                reader.readAsDataURL(event.data);
            }
        };
    }
}
```

#### 2. WebSocket Handler Receives Audio

```python
# app/websocket_handlers.py
@socketio.on('audio_stream')
def handle_audio_stream(data):
    """Handle incoming audio chunk from client."""
    try:
        # 1. Rate limiting check
        if not rate_limiter.allow_request(request.sid):
            emit('error', {'error': 'Rate limit exceeded'})
            return
            
        # 2. Get or create user session
        session = session_manager.get_session(request.sid)
        if not session:
            emit('error', {'error': 'Session not found'})
            return
            
        # 3. Decode base64 audio data
        audio_data = base64.b64decode(data['chunk'].split(',')[1])
        
        # 4. Handle barge-in (user interrupting assistant)
        if data.get('isFirstChunk', False):
            session.interrupt_assistant()
            
        # 5. Add to audio buffer
        session.audio_buffer.add_chunk(audio_data)
        
        # 6. Check if we have complete utterance
        if session.audio_buffer.has_complete_utterance():
            # Process complete audio asynchronously  
            socketio.start_background_task(
                voice_processor.process_complete_audio,
                session.audio_buffer.get_audio(),
                session
            )
            
        # 7. Acknowledge receipt
        emit('audio_received', {
            'chunk_size': len(audio_data),
            'buffer_duration': session.audio_buffer.get_duration()
        })
        
    except Exception as e:
        logger.error(f"Audio streaming error: {e}", exc_info=True)
        emit('error', {'error': 'Audio processing failed'})
```

#### 3. Voice Processor Orchestrates Pipeline

```python
# app/voice_processor.py
class VoiceProcessor:
    async def process_complete_audio(self, audio: bytes, session: Session):
        """Process complete audio utterance through STT→LLM→TTS pipeline."""
        try:
            # Step 1: Speech-to-Text
            self._emit_state_change('transcribing', session.id)
            transcription = await self.speech_service.transcribe_audio(audio)
            
            # Emit transcription to client immediately
            self._emit_transcription(transcription, session.id)
            session.add_to_conversation('user', transcription)
            
            # Step 2: LLM Processing  
            self._emit_state_change('thinking', session.id)
            response = await self.llm_service.generate_response(
                transcription, 
                session.get_conversation_history(),
                session.user_context
            )
            
            # Emit text response
            self._emit_assistant_response(response, session.id)
            session.add_to_conversation('assistant', response)
            
            # Step 3: Text-to-Speech
            self._emit_state_change('speaking', session.id)
            await self._stream_audio_response(response, session)
            
            self._emit_state_change('listening', session.id)
            
        except Exception as e:
            logger.error(f"Processing pipeline error: {e}", exc_info=True)
            self._emit_error(f"Processing failed: {e}", session.id)
    
    def _emit_transcription(self, text: str, session_id: str):
        """Send transcription to client."""
        socketio.emit('transcription', {'text': text}, room=session_id)
    
    async def _stream_audio_response(self, text: str, session: Session):
        """Stream TTS audio back to client in chunks."""
        async for audio_chunk in self.speech_service.synthesize_streaming(text):
            if session.is_interrupted:
                break  # Stop if user interrupted
                
            # Emit audio chunk to client
            socketio.emit('audio_response', {
                'chunk': base64.b64encode(audio_chunk).decode(),
                'format': 'mp3'
            }, room=session.id)
            
            # Small delay to prevent overwhelming client
            await asyncio.sleep(0.01)
```

#### 4. Speech Service Handles OpenAI APIs

```python
# app/speech_service.py
class SpeechService:
    async def transcribe_audio(self, audio_data: bytes) -> str:
        """Convert audio to text using OpenAI Whisper."""
        try:
            # Convert audio format for Whisper
            wav_audio = self._convert_to_wav(audio_data)
            
            # Create temporary file for OpenAI API
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as temp_file:
                temp_file.write(wav_audio)
                temp_file.flush()
                
                # Call OpenAI Whisper API
                with open(temp_file.name, 'rb') as audio_file:
                    transcript = await openai.audio.transcriptions.acreate(
                        model="whisper-1",
                        file=audio_file,
                        language="en"  # Can be auto-detected
                    )
                    
                # Cleanup temp file
                os.unlink(temp_file.name)
                
                return transcript.text
                
        except Exception as e:
            logger.error(f"Transcription failed: {e}")
            raise ProcessingError(f"Speech-to-text failed: {e}")
    
    async def synthesize_streaming(self, text: str) -> AsyncIterator[bytes]:
        """Convert text to speech, yielding audio chunks."""
        try:
            # Call OpenAI TTS API
            response = await openai.audio.speech.acreate(
                model="tts-1",
                voice="alloy", 
                input=text,
                response_format="mp3"
            )
            
            # Stream response in chunks
            chunk_size = 8192
            async for chunk in response.iter_bytes(chunk_size):
                yield chunk
                
        except Exception as e:
            logger.error(f"TTS failed: {e}")
            raise ProcessingError(f"Text-to-speech failed: {e}")
```

### Feature: Session Management

Understanding how user sessions work across WebSocket connections:

#### Session Lifecycle

```python
# app/session_manager.py
class SessionManager:
    def __init__(self):
        self.sessions = {}          # socket_id -> Session
        self.user_sessions = {}     # user_id -> Session  
        self.cleanup_interval = 300 # 5 minutes
        
    def create_session(self, socket_id: str, user_data: dict) -> Session:
        """Create new user session."""
        session = Session(
            socket_id=socket_id,
            user_id=user_data['user_id'],
            user_context=user_data
        )
        
        self.sessions[socket_id] = session
        self.user_sessions[user_data['user_id']] = session
        
        logger.info(f"Created session for user {user_data['user_id']}")
        return session
    
    def cleanup_session(self, socket_id: str):
        """Clean up session resources."""
        if socket_id in self.sessions:
            session = self.sessions[socket_id]
            
            # Cancel any ongoing tasks
            session.cleanup()
            
            # Remove from active sessions
            del self.sessions[socket_id]
            
            # Keep user session for potential reconnection
            # (cleaned up by timeout later)

class Session:
    def __init__(self, socket_id: str, user_id: str, user_context: dict):
        self.socket_id = socket_id
        self.user_id = user_id
        self.user_context = user_context
        self.created_at = time.time()
        self.last_activity = time.time()
        
        # Audio processing state
        self.audio_buffer = AudioBuffer()
        self.is_processing = False
        self.is_interrupted = False
        
        # Conversation state
        self.conversation_history = []
        self.current_task = None  # AsyncIO task
        
    def add_to_conversation(self, role: str, content: str):
        """Add message to conversation history."""
        self.conversation_history.append({
            'role': role,
            'content': content, 
            'timestamp': time.time()
        })
        
        # Keep only last N messages to prevent memory growth
        max_history = current_app.config.get('MAX_CONVERSATION_LENGTH', 20)
        self.conversation_history = self.conversation_history[-max_history:]
        
    def interrupt_assistant(self):
        """Handle user barge-in (interrupting assistant)."""
        self.is_interrupted = True
        
        if self.current_task and not self.current_task.done():
            self.current_task.cancel()
            logger.info(f"Interrupted task for session {self.socket_id}")
```

### Feature: Error Handling Patterns

Real-time applications need robust error handling:

#### WebSocket Error Handling

```python
# app/websocket_handlers.py
@socketio.on_error_default
def default_error_handler(e):
    """Global error handler for unhandled WebSocket errors."""
    logger.error(f"Unhandled WebSocket error: {e}", exc_info=True)
    
    # Send generic error to client
    emit('error', {
        'error': 'A server error occurred',
        'timestamp': time.time()
    })

def handle_processing_error(error: Exception, session_id: str, context: str):
    """Centralized error handling for processing pipeline."""
    # Log with context
    logger.error(f"Processing error in {context}: {error}", 
                 extra={'session_id': session_id}, exc_info=True)
    
    # Determine user-friendly error message
    if isinstance(error, AuthenticationError):
        message = "Authentication failed. Please reconnect."
    elif isinstance(error, RateLimitError):
        message = "Too many requests. Please slow down."
    elif isinstance(error, ProcessingError):
        message = f"Processing failed: {error.user_message}"
    else:
        message = "An unexpected error occurred. Please try again."
    
    # Send to client
    socketio.emit('error', {
        'error': message,
        'context': context,
        'timestamp': time.time()
    }, room=session_id)

# Usage in handlers
@socketio.on('audio_stream')
def handle_audio_stream(data):
    try:
        # Audio processing logic
        process_audio_chunk(data)
    except Exception as e:
        handle_processing_error(e, request.sid, 'audio_stream')
```

#### Graceful Degradation

```python
# app/voice_processor.py
class VoiceProcessor:
    async def process_with_fallback(self, audio: bytes, session: Session):
        """Process audio with fallback strategies."""
        try:
            # Primary: Full pipeline
            return await self.process_complete_audio(audio, session)
            
        except OpenAIRateLimitError:
            # Fallback: Simple echo response
            logger.warning("OpenAI rate limit hit, using fallback response")
            self._emit_assistant_response(
                "I'm experiencing high demand. Please try again in a moment.", 
                session.id
            )
            
        except AWSCredentialsError:
            # Fallback: Text-only response
            logger.error("AWS credentials issue, text-only mode")
            transcription = await self.speech_service.transcribe_audio(audio)
            self._emit_transcription(transcription, session.id)
            self._emit_assistant_response(
                f"I heard: '{transcription}' (Text-only mode active)", 
                session.id
            )
            
        except Exception as e:
            # Last resort: Graceful failure
            logger.error(f"All processing failed: {e}", exc_info=True)
            self._emit_error("Voice processing is temporarily unavailable", session.id)
```

---

## Testing Real-Time Applications

Testing WebSocket applications requires special approaches:

### Unit Testing WebSocket Handlers

```python
# tests/unit/test_websocket_handlers.py
import pytest
from app import create_app, socketio

class TestWebSocketHandlers:
    
    @pytest.fixture
    def app(self):
        """Create test app instance."""
        app = create_app('testing')
        app.config['TESTING'] = True
        return app
    
    @pytest.fixture 
    def client(self, app):
        """Create test WebSocket client."""
        return socketio.test_client(app)
    
    def test_connect_without_auth(self, client):
        """Test connection without authentication."""
        # Connect without JWT token
        received = client.get_received()
        
        # Should receive connection acknowledgment
        assert len(received) == 1
        assert received[0]['name'] == 'connected'
        assert received[0]['args'][0]['auth_required'] is True
    
    def test_audio_stream_requires_auth(self, client):
        """Test audio streaming requires authentication."""
        # Try to send audio without auth
        client.emit('audio_stream', {'chunk': 'fake_audio_data'})
        
        # Should receive error
        received = client.get_received()
        error_event = next((r for r in received if r['name'] == 'error'), None)
        assert error_event is not None
        assert 'authentication' in error_event['args'][0]['error'].lower()
    
    @patch('app.voice_processor.VoiceProcessor.process_complete_audio')
    def test_audio_processing_pipeline(self, mock_process, client, auth_token):
        """Test complete audio processing pipeline."""
        # Authenticate first
        client.emit('authorize', {'token': auth_token})
        
        # Send audio chunk  
        audio_data = base64.b64encode(b'fake_audio').decode()
        client.emit('audio_stream', {
            'chunk': f'data:audio/webm;base64,{audio_data}',
            'isFirstChunk': True
        })
        
        # Verify processing was called
        mock_process.assert_called_once()
        
        # Check acknowledgment
        received = client.get_received()
        ack_event = next((r for r in received if r['name'] == 'audio_received'), None)
        assert ack_event is not None
```

### Integration Testing with Mock Services

```python
# tests/integration/test_voice_pipeline.py
import pytest
from unittest.mock import AsyncMock, patch
import asyncio

class TestVoicePipeline:
    
    @pytest.fixture
    def mock_openai_responses(self):
        """Mock OpenAI API responses."""
        with patch('openai.audio.transcriptions.acreate') as mock_stt, \
             patch('openai.audio.speech.acreate') as mock_tts:
            
            # Mock STT response
            mock_stt.return_value.text = "Hello, how are you?"
            
            # Mock TTS response  
            mock_tts_response = AsyncMock()
            mock_tts_response.iter_bytes = AsyncMock(return_value=[b'audio_chunk_1', b'audio_chunk_2'])
            mock_tts.return_value = mock_tts_response
            
            yield mock_stt, mock_tts
    
    @pytest.fixture
    def mock_aws_responses(self):
        """Mock AWS Bedrock responses."""
        with patch('boto3.client') as mock_client:
            mock_bedrock = AsyncMock()
            mock_bedrock.converse.return_value = {
                'output': {
                    'message': {
                        'content': [{'text': "I'm doing well, thank you for asking!"}]
                    }
                }
            }
            mock_client.return_value = mock_bedrock
            yield mock_bedrock
    
    @pytest.mark.asyncio
    async def test_complete_voice_pipeline(self, app, mock_openai_responses, mock_aws_responses):
        """Test complete voice processing pipeline."""
        mock_stt, mock_tts = mock_openai_responses
        
        # Create test session
        session = Session('test_session', 'test_user', {})
        
        # Process test audio
        voice_processor = VoiceProcessor()
        await voice_processor.process_complete_audio(b'fake_audio', session)
        
        # Verify STT was called
        mock_stt.assert_called_once()
        
        # Verify LLM was called
        mock_aws_responses.converse.assert_called_once()
        
        # Verify TTS was called
        mock_tts.assert_called_once()
        
        # Check conversation history
        assert len(session.conversation_history) == 2
        assert session.conversation_history[0]['role'] == 'user'
        assert session.conversation_history[1]['role'] == 'assistant'
```

### Load Testing WebSocket Connections

```python
# tests/performance/test_concurrent_connections.py
import asyncio
import socketio

class TestConcurrentConnections:
    
    @pytest.mark.asyncio
    async def test_multiple_concurrent_users(self):
        """Test handling multiple concurrent WebSocket connections."""
        
        async def simulate_user_session(user_id):
            """Simulate a single user's voice session."""
            client = socketio.AsyncClient()
            
            try:
                # Connect and authenticate
                await client.connect('http://localhost:5000')
                await client.emit('authorize', {'token': generate_test_jwt(user_id)})
                
                # Send several audio chunks
                for i in range(10):
                    audio_chunk = generate_test_audio_chunk(i)
                    await client.emit('audio_stream', {'chunk': audio_chunk})
                    await asyncio.sleep(0.1)  # Simulate real-time streaming
                
                # Wait for responses
                await asyncio.sleep(5)
                
            finally:
                await client.disconnect()
        
        # Run 50 concurrent user sessions
        tasks = [simulate_user_session(f'user_{i}') for i in range(50)]
        await asyncio.gather(*tasks)
        
        # Check server metrics (would need monitoring setup)
        # assert server_metrics.connection_count <= 50
        # assert server_metrics.error_rate < 0.01
```

---

## Debugging WebSocket Applications

### Browser-Side Debugging

**Chrome Developer Tools:**

1. **Network Tab → WS (WebSocket)**
   - View WebSocket connection status
   - Inspect message frames (sent/received)
   - Check connection timing

2. **Console Debugging:**
```javascript
// Add debug logging to voice_client_streaming.js
socket.on('*', (eventName, ...args) => {
    console.group(`🔌 WebSocket Event: ${eventName}`);
    console.log('Data:', args);
    console.log('Timestamp:', new Date().toISOString());
    console.groupEnd();
});

// Monitor audio recording
mediaRecorder.ondataavailable = (event) => {
    console.log(`🎤 Audio chunk: ${event.data.size} bytes`);
    // ... existing code
};
```

3. **Application Tab → Storage**
   - Check localStorage for session data
   - Inspect IndexedDB for cached audio

### Server-Side Debugging

**Structured Logging:**
```python
# app/websocket_handlers.py
import logging
import json

# Configure structured logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

# Create logger with extra context
logger = logging.getLogger(__name__)

@socketio.on('audio_stream')
def handle_audio_stream(data):
    # Log with structured context
    logger.info("Audio chunk received", extra={
        'session_id': request.sid,
        'chunk_size': len(data.get('chunk', '')),
        'is_first_chunk': data.get('isFirstChunk', False),
        'event': 'audio_stream_received'
    })
    
    try:
        # Process audio
        process_audio_chunk(data)
        
        logger.debug("Audio processing completed", extra={
            'session_id': request.sid,
            'event': 'audio_processing_completed'
        })
        
    except Exception as e:
        logger.error("Audio processing failed", extra={
            'session_id': request.sid,
            'error': str(e),
            'event': 'audio_processing_failed'
        }, exc_info=True)
```

**Performance Monitoring:**
```python
# app/performance.py
import time
import functools
from typing import Callable

def monitor_performance(func: Callable) -> Callable:
    """Decorator to monitor function performance."""
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        start_time = time.time()
        
        try:
            result = await func(*args, **kwargs)
            duration = time.time() - start_time
            
            logger.info(f"Performance: {func.__name__}", extra={
                'function': func.__name__,
                'duration_seconds': duration,
                'status': 'success'
            })
            
            return result
            
        except Exception as e:
            duration = time.time() - start_time
            
            logger.error(f"Performance: {func.__name__} failed", extra={
                'function': func.__name__,
                'duration_seconds': duration,  
                'status': 'error',
                'error': str(e)
            })
            raise
            
    return wrapper

# Usage
@monitor_performance
async def transcribe_audio(self, audio_data: bytes) -> str:
    # ... transcription logic
    pass
```

### Memory Leak Detection

WebSocket applications can leak memory through unclosed connections and retained session data:

```python
# app/monitoring.py
import psutil
import gc
from typing import Dict, Any

class MemoryMonitor:
    def __init__(self):
        self.baseline_memory = None
        
    def start_monitoring(self):
        """Establish memory baseline."""
        gc.collect()  # Force garbage collection
        process = psutil.Process()
        self.baseline_memory = process.memory_info().rss / 1024 / 1024  # MB
        
    def check_memory_usage(self) -> Dict[str, Any]:
        """Check current memory usage vs baseline."""
        gc.collect()
        process = psutil.Process()
        current_memory = process.memory_info().rss / 1024 / 1024  # MB
        
        return {
            'current_mb': current_memory,
            'baseline_mb': self.baseline_memory,
            'growth_mb': current_memory - self.baseline_memory if self.baseline_memory else 0,
            'active_sessions': len(session_manager.sessions),
            'gc_objects': len(gc.get_objects())
        }

# Schedule periodic memory checks
@socketio.on('connect')
def handle_connect():
    # ... connection logic
    
    # Log memory usage periodically
    if len(session_manager.sessions) % 10 == 0:  # Every 10 connections
        memory_info = memory_monitor.check_memory_usage()
        logger.info("Memory usage check", extra=memory_info)
```

---

## Performance Considerations

### WebSocket Connection Limits

**Operating System Limits:**
- **File Descriptors**: Each WebSocket connection uses a file descriptor
- **Memory**: Each connection requires memory for buffers
- **CPU**: Message processing and context switching overhead

### Threading vs Eventlet: Why We Use gthread

**Understanding Worker Classes:**

Our application uses **gthread** (threading) worker class instead of eventlet. Here's why:

#### Threading Model (gthread - Current Choice)
```python
# Production deployment with threading
gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"
```

**Advantages:**
- **Stability**: True OS threads, no monkey patching required
- **Compatibility**: Works with all Python libraries without modification
- **Debugging**: Standard Python debugging tools work normally
- **Memory Isolation**: Thread-local storage works as expected
- **OpenAI SDK Compatible**: No issues with HTTP client libraries

**How it works:**
```python
# Each WebSocket connection gets handled by a thread
Thread 1: User A's audio processing
Thread 2: User B's audio processing  
Thread 3: User C's audio processing
# Up to 10 concurrent threads (configurable)
```

#### Eventlet Model (Previously Considered, Now Dropped)
```python
# ❌ We no longer support this approach
# gunicorn --worker-class eventlet --worker-connections 1000 app:create_app()
```

**Why we dropped eventlet:**
- **Monkey Patching Issues**: Eventlet patches Python's standard library, causing conflicts
- **OpenAI SDK Problems**: HTTP clients don't work reliably with monkey-patched sockets
- **Debugging Complexity**: Stack traces become confusing due to patching
- **Library Compatibility**: Many libraries break when socket operations are patched
- **Async/Await Conflicts**: Modern async/await doesn't mix well with eventlet

#### Gevent vs Threading
```python
# Option: Gevent (Alternative async approach)
gunicorn --worker-class gevent --worker-connections 1000 app:create_app()
```

**Gevent characteristics:**
- **Green Threads**: Cooperative multitasking, single OS thread
- **Better than Eventlet**: More stable monkey patching
- **Higher Concurrency**: Can handle more connections per process
- **Still Complex**: Requires careful library compatibility checking

**Why we chose threading over gevent:**
- **Simplicity**: No monkey patching, standard Python behavior
- **Reliability**: Better tested with our specific library stack
- **Maintainability**: Easier for team members to understand and debug
- **Voice App Characteristics**: Our app is more CPU-bound (audio processing) than I/O-bound

### Scaling Strategies

```python
# Option 1: Single Process with Threading (Current - Recommended)
gunicorn --worker-class gthread --threads 10 --workers 1 app:create_app()
# ✅ Best for: Development, small-medium deployments
# ✅ Pros: Simple, reliable, good for audio processing
# ❌ Cons: Limited to ~10-50 concurrent users per process

# Option 2: Multiple Processes with Load Balancer
gunicorn --workers 4 --worker-connections 1000 app:create_app()  
# ✅ Best for: High-scale deployments
# ✅ Pros: Can handle hundreds of concurrent users
# ❌ Cons: Requires sticky sessions, more complex deployment

# Option 3: Gevent Workers (Advanced)
gunicorn --worker-class gevent --worker-connections 1000 app:create_app()
# ✅ Best for: I/O-heavy applications
# ❌ Cons: Monkey patching complexity, harder to debug
```

### Performance Characteristics

**Threading Model Performance:**
```python
# Typical performance with gthread
Concurrent Users: 10-50 per process
Memory Usage: ~50-100MB per process
CPU Usage: Higher (due to true parallelism)
Latency: Low and consistent
Debugging: Easy
```

**Why Threading Works Well for Voice Apps:**
1. **Audio Processing**: CPU-intensive tasks benefit from true parallelism
2. **External API Calls**: I/O operations release GIL, allowing concurrency
3. **User Count**: Voice apps typically have fewer concurrent users than chat apps
4. **Latency Sensitive**: Threading provides consistent, predictable performance

### Migration from Eventlet

If you're migrating from eventlet-based code:

```python
# Old eventlet approach (❌ No longer supported)
import eventlet
eventlet.monkey_patch()

@socketio.on('audio_stream')
def handle_audio(data):
    # Eventlet would handle this cooperatively
    eventlet.sleep(0)  # Yield control
    process_audio(data)

# New threading approach (✅ Current)
import asyncio
from concurrent.futures import ThreadPoolExecutor

@socketio.on('audio_stream') 
def handle_audio(data):
    # Use proper async/await with threading
    socketio.start_background_task(process_audio_async, data)

async def process_audio_async(data):
    # Proper async processing
    result = await some_io_operation(data)
    return result
```

### Best Practices for Threading Model

1. **Keep Handlers Light**: WebSocket handlers should be thin wrappers
```python
# Good ✅
@socketio.on('audio_stream')
def handle_audio(data):
    socketio.start_background_task(process_audio_heavy, data)

# Bad ❌ - Blocks other connections
@socketio.on('audio_stream')  
def handle_audio(data):
    heavy_processing(data)  # Blocks thread for too long
```

2. **Use Background Tasks**: Offload heavy work to background threads
```python
# Process audio in background thread
socketio.start_background_task(voice_processor.process_audio, audio_data, session)
```

3. **Thread Safety**: Be careful with shared state
```python
# Thread-safe session management
class ThreadSafeSessionManager:
    def __init__(self):
        self._sessions = {}
        self._lock = threading.Lock()
    
    def get_session(self, session_id):
        with self._lock:
            return self._sessions.get(session_id)
```

### Audio Processing Optimization

**Chunking Strategy:**
```python
# app/audio_buffer.py
class OptimizedAudioBuffer:
    def __init__(self, target_chunk_duration=1.0):
        self.target_chunk_duration = target_chunk_duration
        self.sample_rate = 16000
        self.target_chunk_size = int(self.sample_rate * target_chunk_duration * 2)  # 2 bytes per sample
        
    def should_process_chunk(self, current_buffer_size: int) -> bool:
        """Determine if buffer is ready for processing."""
        # Balance between latency and processing efficiency
        return (
            current_buffer_size >= self.target_chunk_size or  # Target size reached
            self._detect_speech_pause() or                    # Natural pause
            self._timeout_reached()                           # Prevent infinite waiting
        )
```

**Caching Strategy:**
```python
# app/cache.py
from functools import lru_cache
import hashlib

class ResponseCache:
    """Cache common responses to reduce API calls."""
    
    def __init__(self, max_size=1000):
        self.cache = {}
        self.max_size = max_size
        
    def get_cache_key(self, text: str, voice: str, model: str) -> str:
        """Generate cache key for TTS request."""
        content = f"{text}:{voice}:{model}"
        return hashlib.md5(content.encode()).hexdigest()
    
    async def get_or_generate_speech(self, text: str, voice: str = 'alloy') -> bytes:
        """Get cached speech or generate new."""
        cache_key = self.get_cache_key(text, voice, 'tts-1')
        
        if cache_key in self.cache:
            logger.debug(f"TTS cache hit for: {text[:50]}...")
            return self.cache[cache_key]
        
        # Generate new speech
        audio_data = await self.tts_service.synthesize(text, voice)
        
        # Cache if not too large
        if len(audio_data) < 1024 * 1024:  # 1MB limit
            self.cache[cache_key] = audio_data
            
            # Evict oldest if cache full
            if len(self.cache) > self.max_size:
                oldest_key = next(iter(self.cache))
                del self.cache[oldest_key]
        
        return audio_data
```

### Rate Limiting Implementation

```python
# app/rate_limiter.py
import time
from collections import defaultdict, deque
from typing import Dict, Deque

class TokenBucketRateLimiter:
    """Token bucket rate limiting for WebSocket connections."""
    
    def __init__(self, requests_per_minute: int = 60, burst_size: int = 10):
        self.requests_per_minute = requests_per_minute
        self.burst_size = burst_size
        self.refill_rate = requests_per_minute / 60.0  # tokens per second
        
        # Per-session token buckets
        self.buckets: Dict[str, Dict] = defaultdict(lambda: {
            'tokens': self.burst_size,
            'last_refill': time.time()
        })
    
    def allow_request(self, session_id: str) -> bool:
        """Check if request is allowed for session."""
        now = time.time()
        bucket = self.buckets[session_id]
        
        # Refill tokens based on elapsed time
        elapsed = now - bucket['last_refill']
        tokens_to_add = elapsed * self.refill_rate
        bucket['tokens'] = min(self.burst_size, bucket['tokens'] + tokens_to_add)
        bucket['last_refill'] = now
        
        # Check if request allowed
        if bucket['tokens'] >= 1:
            bucket['tokens'] -= 1
            return True
        
        return False
    
    def cleanup_old_buckets(self, max_age: int = 3600):
        """Remove inactive session buckets."""
        now = time.time()
        old_sessions = [
            sid for sid, bucket in self.buckets.items()
            if now - bucket['last_refill'] > max_age
        ]
        
        for sid in old_sessions:
            del self.buckets[sid]

# Usage in websocket handler
rate_limiter = TokenBucketRateLimiter(requests_per_minute=120)  # 2 per second

@socketio.on('audio_stream')
def handle_audio_stream(data):
    if not rate_limiter.allow_request(request.sid):
        emit('error', {'error': 'Rate limit exceeded. Please slow down.'})
        return
    
    # Process audio
    process_audio_chunk(data)
```

---

## Common Patterns and Best Practices

### Error Recovery Patterns

**Circuit Breaker Pattern:**
```python
import time
from enum import Enum
from typing import Callable, Any

class CircuitState(Enum):
    CLOSED = "closed"      # Normal operation
    OPEN = "open"          # Failing, reject requests  
    HALF_OPEN = "half_open" # Testing if service recovered

class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time = None
        self.state = CircuitState.CLOSED
        
    async def call(self, func: Callable, *args, **kwargs) -> Any:
        """Call function with circuit breaker protection."""
        if self.state == CircuitState.OPEN:
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = CircuitState.HALF_OPEN
            else:
                raise CircuitOpenError("Service temporarily unavailable")
        
        try:
            result = await func(*args, **kwargs)
            
            # Success - reset failure count
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.CLOSED
            self.failure_count = 0
            
            return result
            
        except Exception as e:
            self.failure_count += 1
            self.last_failure_time = time.time()
            
            if self.failure_count >= self.failure_threshold:
                self.state = CircuitState.OPEN
                
            raise

# Usage
openai_circuit_breaker = CircuitBreaker(failure_threshold=3, recovery_timeout=30)

class SpeechService:
    async def transcribe_with_circuit_breaker(self, audio: bytes) -> str:
        try:
            return await openai_circuit_breaker.call(
                self._transcribe_internal, audio
            )
        except CircuitOpenError:
            # Fallback: Return cached response or error message
            return "Speech processing temporarily unavailable"
```

### Graceful Shutdown Pattern

```python
import signal
import asyncio
from typing import List

class GracefulShutdownManager:
    def __init__(self):
        self.shutdown_event = asyncio.Event()
        self.active_tasks: List[asyncio.Task] = []
        
    def setup_signal_handlers(self):
        """Setup signal handlers for graceful shutdown."""
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)
        
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        logger.info(f"Received shutdown signal {signum}")
        self.shutdown_event.set()
        
    async def shutdown_sequence(self):
        """Execute graceful shutdown sequence."""
        logger.info("Starting graceful shutdown...")
        
        # 1. Stop accepting new connections
        socketio.stop()
        
        # 2. Wait for active audio processing to complete
        logger.info(f"Waiting for {len(self.active_tasks)} tasks to complete...")
        
        try:
            await asyncio.wait_for(
                asyncio.gather(*self.active_tasks, return_exceptions=True),
                timeout=30  # 30 second timeout
            )
        except asyncio.TimeoutError:
            logger.warning("Some tasks didn't complete in time, cancelling...")
            for task in self.active_tasks:
                task.cancel()
                
        # 3. Close database connections, cleanup resources
        await self._cleanup_resources()
        
        logger.info("Graceful shutdown completed")
        
    async def _cleanup_resources(self):
        """Cleanup application resources."""
        # Close database connections
        # Clear caches
        # Save session data
        pass

# Usage in main application
shutdown_manager = GracefulShutdownManager()
shutdown_manager.setup_signal_handlers()

@socketio.on('audio_stream')
def handle_audio_stream(data):
    # Track active tasks for graceful shutdown
    task = asyncio.create_task(process_audio_async(data))
    shutdown_manager.active_tasks.append(task)
    
    # Remove from tracking when complete
    task.add_done_callback(lambda t: shutdown_manager.active_tasks.remove(t))
```

### Configuration Validation Pattern

```python
from typing import Dict, Any, List
from dataclasses import dataclass

@dataclass
class ConfigError:
    key: str
    message: str
    severity: str = 'error'  # 'error', 'warning', 'info'

class ConfigValidator:
    def __init__(self):
        self.errors: List[ConfigError] = []
        
    def validate_config(self, config: Dict[str, Any]) -> List[ConfigError]:
        """Validate application configuration."""
        self.errors = []
        
        # Required API keys
        self._check_required('OPENAI_API_KEY', config)
        self._check_required('AWS_ACCESS_KEY_ID', config)  
        self._check_required('AWS_SECRET_ACCESS_KEY', config)
        
        # Validate ranges
        self._check_range('BEDROCK_TEMPERATURE', config, 0.0, 1.0)
        self._check_range('AUDIO_SAMPLE_RATE', config, 8000, 48000)
        
        # Validate choices
        self._check_choices('OPENAI_TTS_VOICE', config, 
                          ['alloy', 'echo', 'fable', 'onyx', 'nova', 'shimmer'])
        
        # Performance warnings
        if config.get('AUDIO_CHUNK_SIZE', 4096) > 16384:
            self.errors.append(ConfigError(
                'AUDIO_CHUNK_SIZE', 
                'Large chunk size may increase latency',
                'warning'
            ))
            
        return self.errors
    
    def _check_required(self, key: str, config: Dict[str, Any]):
        if not config.get(key):
            self.errors.append(ConfigError(key, f'{key} is required'))
    
    def _check_range(self, key: str, config: Dict[str, Any], min_val: float, max_val: float):
        value = config.get(key)
        if value is not None and not (min_val <= float(value) <= max_val):
            self.errors.append(ConfigError(
                key, f'{key} must be between {min_val} and {max_val}'
            ))
    
    def _check_choices(self, key: str, config: Dict[str, Any], choices: List[str]):
        value = config.get(key)
        if value and value not in choices:
            self.errors.append(ConfigError(
                key, f'{key} must be one of: {", ".join(choices)}'
            ))

# Usage in application startup
def validate_startup_config():
    validator = ConfigValidator()
    errors = validator.validate_config(current_app.config)
    
    # Handle errors
    critical_errors = [e for e in errors if e.severity == 'error']
    if critical_errors:
        for error in critical_errors:
            logger.error(f"Config error: {error.key} - {error.message}")
        raise SystemExit("Configuration validation failed")
    
    # Log warnings
    warnings = [e for e in errors if e.severity == 'warning']
    for warning in warnings:
        logger.warning(f"Config warning: {warning.key} - {warning.message}")
```

---

## Final Notes for Contributors

### Learning Path Recommendations

1. **Start with Flask Basics**: Understand request/response cycle, app contexts, configuration
2. **Learn WebSocket Concepts**: Understand real-time communication, connection lifecycle  
3. **Practice with Socket.IO**: Build simple chat application to understand events/rooms
4. **Study Async Programming**: Learn asyncio, async/await patterns in Python
5. **Audio Processing Basics**: Understand sampling rates, formats, streaming concepts

### Recommended Reading

- **Flask Documentation**: https://flask.palletsprojects.com/
- **Flask-SocketIO Guide**: https://flask-socketio.readthedocs.io/
- **WebSocket Protocol RFC**: https://tools.ietf.org/html/rfc6455
- **Python Asyncio Documentation**: https://docs.python.org/3/library/asyncio.html
- **Real-Time Web Applications**: "High Performance Browser Networking" by Ilya Grigorik

### Contributing Workflow

1. **Understand the Feature**: Read relevant sections of this guide
2. **Study Existing Code**: Follow similar patterns in the codebase  
3. **Write Tests First**: Test-driven development for complex features
4. **Implement Incrementally**: Small, focused commits
5. **Test Thoroughly**: Unit tests, integration tests, manual testing
6. **Document Changes**: Update this guide if adding new patterns

### Getting Help

- **Code Reviews**: Ask for reviews on architectural decisions
- **Discord/Slack**: Real-time help from team members  
- **Documentation**: This guide, README.md, and inline code comments
- **Testing**: Run existing tests to understand expected behavior

