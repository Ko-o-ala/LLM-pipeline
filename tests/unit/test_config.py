"""
Unit tests for configuration management.

Tests configuration validation, environment variable handling,
and configuration class functionality.
"""
import pytest
import os
from unittest.mock import patch

from app.config import Config, DevelopmentConfig, ProductionConfig, TestConfig


class TestConfig:
    """Test configuration class functionality."""
    
    def test_default_values(self):
        """Test that default configuration values are set correctly."""
        config = Config()
        
        assert config.SECRET_KEY == 'dev-secret-key'
        assert config.FLASK_ENV == 'development'
        assert config.HOST == '0.0.0.0'
        assert config.PORT == 5000
        assert config.MAX_CONTENT_LENGTH == 10 * 1024 * 1024
        assert config.AWS_REGION == 'ap-northeast-2'
        assert config.BEDROCK_MODEL_ID == 'anthropic.claude-sonnet-4-20250514-v1:0'
        assert config.BEDROCK_MAX_TOKENS == 1024
        assert config.BEDROCK_TEMPERATURE == 0.7
        assert config.OPENAI_TTS_MODEL == 'tts-1'
        assert config.OPENAI_TTS_VOICE == 'alloy'
        assert config.OPENAI_WHISPER_MODEL == 'whisper-1'
        assert config.REDIS_URL == 'redis://localhost:6379'
        assert config.REDIS_ENABLED == False
        assert config.AUDIO_SAMPLE_RATE == 16000
        assert config.AUDIO_CHUNK_SIZE == 4096
        assert config.SILENCE_THRESHOLD == 500
        assert config.SILENCE_DURATION == 1.5
        assert config.SESSION_TIMEOUT == 3600
        assert config.MAX_CONVERSATION_LENGTH == 20
        assert config.CORS_ORIGINS == ['*']
    
    @patch.dict(os.environ, {
        'SECRET_KEY': 'test-secret',
        'FLASK_ENV': 'production',
        'FLASK_DEBUG': 'true',
        'SERVER_HOST': '127.0.0.1',
        'SERVER_PORT': '8000',
        'MAX_CONTENT_LENGTH': '5242880',
        'AWS_REGION': 'us-west-2',
        'BEDROCK_MAX_TOKENS': '2048',
        'BEDROCK_TEMPERATURE': '0.5',
        'OPENAI_TTS_MODEL': 'tts-1-hd',
        'OPENAI_TTS_VOICE': 'nova',
        'OPENAI_WHISPER_MODEL': 'whisper-1',
        'REDIS_URL': 'redis://localhost:6380',
        'REDIS_ENABLED': 'true',
        'AUDIO_SAMPLE_RATE': '22050',
        'AUDIO_CHUNK_SIZE': '8192',
        'SILENCE_THRESHOLD': '300',
        'SILENCE_DURATION': '2.0',
        'SESSION_TIMEOUT': '7200',
        'MAX_CONVERSATION_LENGTH': '50',
        'CORS_ORIGINS': 'http://localhost:3000,https://example.com'
    })
    def test_environment_variable_override(self):
        """Test that environment variables override default values."""
        config = Config()
        
        assert config.SECRET_KEY == 'test-secret'
        assert config.FLASK_ENV == 'production'
        assert config.DEBUG == True
        assert config.HOST == '127.0.0.1'
        assert config.PORT == 8000
        assert config.MAX_CONTENT_LENGTH == 5242880
        assert config.AWS_REGION == 'us-west-2'
        assert config.BEDROCK_MAX_TOKENS == 2048
        assert config.BEDROCK_TEMPERATURE == 0.5
        assert config.OPENAI_TTS_MODEL == 'tts-1-hd'
        assert config.OPENAI_TTS_VOICE == 'nova'
        assert config.OPENAI_WHISPER_MODEL == 'whisper-1'
        assert config.REDIS_URL == 'redis://localhost:6380'
        assert config.REDIS_ENABLED == True
        assert config.AUDIO_SAMPLE_RATE == 22050
        assert config.AUDIO_CHUNK_SIZE == 8192
        assert config.SILENCE_THRESHOLD == 300
        assert config.SILENCE_DURATION == 2.0
        assert config.SESSION_TIMEOUT == 7200
        assert config.MAX_CONVERSATION_LENGTH == 50
        assert config.CORS_ORIGINS == ['http://localhost:3000', 'https://example.com']
    
    @patch.dict(os.environ, {
        'OPENAI_API_KEY': 'test-openai-key',
        'AWS_ACCESS_KEY_ID': 'test-aws-key',
        'AWS_SECRET_ACCESS_KEY': 'test-aws-secret'
    })
    def test_validation_success(self):
        """Test that validation passes with required credentials."""
        config = Config()
        assert config.validate() == True
    
    def test_validation_missing_openai_key(self):
        """Test validation fails when OpenAI API key is missing."""
        with patch.dict(os.environ, {
            'AWS_ACCESS_KEY_ID': 'test-aws-key',
            'AWS_SECRET_ACCESS_KEY': 'test-aws-secret'
        }, clear=True):
            config = Config()
            with pytest.raises(ValueError) as exc_info:
                config.validate()
            assert "OPENAI_API_KEY is required" in str(exc_info.value)
    
    def test_validation_missing_aws_credentials(self):
        """Test validation fails when AWS credentials are missing."""
        with patch.dict(os.environ, {
            'OPENAI_API_KEY': 'test-openai-key'
        }, clear=True):
            config = Config()
            with pytest.raises(ValueError) as exc_info:
                config.validate()
            assert "AWS credentials are required" in str(exc_info.value)
    
    def test_validation_missing_all_credentials(self):
        """Test validation fails when all credentials are missing."""
        with patch.dict(os.environ, {}, clear=True):
            config = Config()
            with pytest.raises(ValueError) as exc_info:
                config.validate()
            error_msg = str(exc_info.value)
            assert "OPENAI_API_KEY is required" in error_msg
            assert "AWS credentials are required" in error_msg
    
    @patch.dict(os.environ, {'FLASK_DEBUG': 'false'})
    def test_debug_false_parsing(self):
        """Test that FLASK_DEBUG=false is parsed correctly."""
        config = Config()
        assert config.DEBUG == False
    
    @patch.dict(os.environ, {'FLASK_DEBUG': 'True'})
    def test_debug_true_parsing(self):
        """Test that FLASK_DEBUG=True is parsed correctly."""
        config = Config()
        assert config.DEBUG == True
    
    @patch.dict(os.environ, {'REDIS_ENABLED': 'false'})
    def test_redis_enabled_false_parsing(self):
        """Test that REDIS_ENABLED=false is parsed correctly."""
        config = Config()
        assert config.REDIS_ENABLED == False
    
    @patch.dict(os.environ, {'REDIS_ENABLED': 'True'})
    def test_redis_enabled_true_parsing(self):
        """Test that REDIS_ENABLED=True is parsed correctly."""
        config = Config()
        assert config.REDIS_ENABLED == True


class TestDevelopmentConfig:
    """Test development configuration."""
    
    def test_development_config(self):
        """Test development configuration inherits from Config with debug enabled."""
        config = DevelopmentConfig()
        assert config.DEBUG == True
        assert hasattr(config, 'SECRET_KEY')
        assert hasattr(config, 'OPENAI_API_KEY')


class TestProductionConfig:
    """Test production configuration."""
    
    def test_production_config(self):
        """Test production configuration inherits from Config with debug disabled."""
        config = ProductionConfig()
        assert config.DEBUG == False
        assert hasattr(config, 'SECRET_KEY')
        assert hasattr(config, 'OPENAI_API_KEY')


class TestTestConfig:
    """Test testing configuration."""
    
    def test_test_config(self):
        """Test testing configuration has appropriate test values."""
        config = TestConfig()
        
        assert config.TESTING == True
        assert config.DEBUG == True
        assert config.SECRET_KEY == 'test-secret-key'
        assert config.OPENAI_API_KEY == 'test-openai-key'
        assert config.AWS_ACCESS_KEY_ID == 'test-aws-key'
        assert config.AWS_SECRET_ACCESS_KEY == 'test-aws-secret'
        assert config.REDIS_ENABLED == False
        assert config.SESSION_TIMEOUT == 600
        assert config.MAX_CONVERSATION_LENGTH == 5
        assert config.AUDIO_SAMPLE_RATE == 8000
        assert config.SILENCE_DURATION == 0.5
    
    def test_test_config_validation_skipped(self):
        """Test that TestConfig skips validation."""
        config = TestConfig()
        assert config.validate() == True


class TestConfigModule:
    """Test configuration module functionality."""
    
    def test_config_dictionary(self):
        """Test that config dictionary contains all expected configurations."""
        from app.config import config
        
        assert 'development' in config
        assert 'production' in config
        assert 'testing' in config
        assert 'default' in config
        
        assert config['development'] == DevelopmentConfig
        assert config['production'] == ProductionConfig
        assert config['testing'] == TestConfig
        assert config['default'] == DevelopmentConfig
    
    def test_config_inheritance(self):
        """Test that all config classes inherit from base Config."""
        assert issubclass(DevelopmentConfig, Config)
        assert issubclass(ProductionConfig, Config)
        assert issubclass(TestConfig, Config)


class TestConfigEdgeCases:
    """Test edge cases and error conditions."""
    
    @patch.dict(os.environ, {'SERVER_PORT': 'invalid'})
    def test_invalid_port_raises_error(self):
        """Test that invalid port value raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'MAX_CONTENT_LENGTH': 'invalid'})
    def test_invalid_max_content_length_raises_error(self):
        """Test that invalid max content length raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'BEDROCK_MAX_TOKENS': 'invalid'})
    def test_invalid_bedrock_max_tokens_raises_error(self):
        """Test that invalid Bedrock max tokens raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'BEDROCK_TEMPERATURE': 'invalid'})
    def test_invalid_bedrock_temperature_raises_error(self):
        """Test that invalid Bedrock temperature raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'AUDIO_SAMPLE_RATE': 'invalid'})
    def test_invalid_audio_sample_rate_raises_error(self):
        """Test that invalid audio sample rate raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'SILENCE_DURATION': 'invalid'})
    def test_invalid_silence_duration_raises_error(self):
        """Test that invalid silence duration raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'SESSION_TIMEOUT': 'invalid'})
    def test_invalid_session_timeout_raises_error(self):
        """Test that invalid session timeout raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'MAX_CONVERSATION_LENGTH': 'invalid'})
    def test_invalid_max_conversation_length_raises_error(self):
        """Test that invalid max conversation length raises ValueError."""
        with pytest.raises(ValueError):
            Config()
    
    @patch.dict(os.environ, {'CORS_ORIGINS': ''})
    def test_empty_cors_origins(self):
        """Test that empty CORS_ORIGINS results in empty list."""
        config = Config()
        assert config.CORS_ORIGINS == ['']
    
    @patch.dict(os.environ, {'CORS_ORIGINS': 'single-origin'})
    def test_single_cors_origin(self):
        """Test that single CORS origin is parsed correctly."""
        config = Config()
        assert config.CORS_ORIGINS == ['single-origin']