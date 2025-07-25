import pytest
import os
import sys
import tempfile
import io
from unittest.mock import Mock, patch, MagicMock
import asyncio
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app import create_app
from app.config import TestConfig

@pytest.fixture
def app():
    """Create Flask app with test configuration."""
    app = create_app('testing')
    app.config.update({
        "TESTING": True,
    })
    with app.app_context():
        yield app

@pytest.fixture
def client(app):
    """Flask test client."""
    return app.test_client()

@pytest.fixture
def runner(app):
    """Flask CLI test runner."""
    return app.test_cli_runner()

@pytest.fixture
def socketio_client(app):
    """Socket.IO test client."""
    from app.websocket_handlers import socketio
    return socketio.test_client(app)

# Mock fixtures for external services

@pytest.fixture
def mock_openai_client():
    """Mock OpenAI client."""
    client = Mock()
    
    # Mock Whisper transcription
    client.audio.transcriptions.create.return_value = Mock(
        text="This is a test transcription"
    )
    
    # Mock TTS speech generation
    mock_response = Mock()
    mock_response.iter_bytes.return_value = [b"fake_audio_data"]
    client.audio.speech.create.return_value = mock_response
    
    return client

@pytest.fixture
def mock_bedrock_client():
    """Mock AWS Bedrock client."""
    client = Mock()
    
    # Mock Claude response
    mock_response = {
        'body': Mock()
    }
    
    # Mock streaming response
    def mock_iter_events():
        yield {
            'chunk': {
                'bytes': b'{"type": "content_block_delta", "delta": {"text": "Test response"}}'
            }
        }
        yield {
            'chunk': {
                'bytes': b'{"type": "message_stop"}'
            }
        }
    
    mock_response['body'].iter_events.return_value = mock_iter_events()
    client.invoke_model_with_response_stream.return_value = mock_response
    
    return client

@pytest.fixture
def mock_redis():
    """Mock Redis client."""
    redis_client = Mock()
    redis_data = {}
    
    def set_data(key, value, ex=None):
        redis_data[key] = value
        return True
    
    def get_data(key):
        return redis_data.get(key)
    
    def delete_data(key):
        return redis_data.pop(key, None) is not None
    
    def scan_keys(match=None):
        keys = list(redis_data.keys())
        if match:
            # Simple pattern matching for tests
            pattern = match.replace('*', '')
            keys = [k for k in keys if pattern in k]
        return (0, keys)
    
    redis_client.set.side_effect = set_data
    redis_client.get.side_effect = get_data
    redis_client.delete.side_effect = delete_data
    redis_client.scan.side_effect = scan_keys
    redis_client.ping.return_value = True
    
    return redis_client

# Audio test data fixtures

@pytest.fixture
def sample_audio_data():
    """Sample audio data for testing."""
    # Create a simple WAV-like header + data
    return b'RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x40\x1f\x00\x00\x80\x3e\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00' + b'\x00' * 100

@pytest.fixture
def sample_webm_data():
    """Sample WebM audio data for testing."""
    # Simple WebM header-like data
    return b'\x1a\x45\xdf\xa3' + b'\x00' * 200

@pytest.fixture
def sample_mp3_data():
    """Sample MP3 audio data for testing."""
    # Simple MP3 header-like data
    return b'\xff\xfb' + b'\x00' * 100

@pytest.fixture
def audio_chunks():
    """Multiple audio chunks for buffer testing."""
    return [
        b'chunk1' + b'\x00' * 50,
        b'chunk2' + b'\x00' * 50,
        b'chunk3' + b'\x00' * 50,
    ]

# Session test data fixtures

@pytest.fixture
def sample_session_data():
    """Sample session data for testing."""
    return {
        'id': 'test-session-123',
        'created_at': 1234567890.0,
        'last_activity': 1234567890.0,
        'conversation_history': [
            {
                'timestamp': 1234567890.0,
                'user': 'Hello, how are you?',
                'assistant': 'I am doing well, thank you!'
            }
        ],
        'metadata': {
            'message_count': 1,
            'total_duration': 45.5
        }
    }

@pytest.fixture
def conversation_history():
    """Sample conversation history."""
    return [
        {'timestamp': 1234567890.0, 'user': 'Hello', 'assistant': 'Hi there!'},
        {'timestamp': 1234567891.0, 'user': 'How are you?', 'assistant': 'I am well!'},
    ]

# Async test utilities

@pytest.fixture
def event_loop():
    """Create an event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()

# Mock callback fixtures

@pytest.fixture
def mock_callback():
    """Mock callback function for voice processor testing."""
    return Mock()

@pytest.fixture
def mock_progress_callback():
    """Mock progress callback for testing."""
    return Mock()

# Test configuration overrides

@pytest.fixture
def test_config():
    """Test configuration dictionary."""
    return {
        'TESTING': True,
        'OPENAI_API_KEY': 'test-key',
        'AWS_ACCESS_KEY_ID': 'test-aws-key',
        'AWS_SECRET_ACCESS_KEY': 'test-aws-secret',
        'REDIS_ENABLED': False,
        'AUDIO_SAMPLE_RATE': 8000,
        'SILENCE_DURATION': 0.5,
        'SESSION_TIMEOUT': 600,
        'MAX_CONVERSATION_LENGTH': 5,
    }

# Temporary file fixtures

@pytest.fixture
def temp_audio_file():
    """Temporary audio file for testing."""
    with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
        # Write simple WAV header + data
        f.write(b'RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x40\x1f\x00\x00\x80\x3e\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00')
        f.write(b'\x00' * 1000)  # Audio data
        yield f.name
    os.unlink(f.name)

# Pytest configuration

@pytest.fixture(autouse=True)
def reset_singletons():
    """Reset any singleton instances between tests."""
    # Clear any module-level caches or singletons
    yield
    # Cleanup after test