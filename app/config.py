"""Configuration management for the Voice Assistant application.

This module provides centralized configuration management for all application
components including Flask settings, AWS credentials, OpenAI API settings,
Redis configuration, and audio processing parameters.

The configuration is loaded from environment variables, with defaults provided
for development. Production deployments should set all required environment
variables appropriately.

Configuration Classes:
    Config: Base configuration with all settings
    DevelopmentConfig: Development-specific overrides
    ProductionConfig: Production-specific overrides
    TestConfig: Test-specific configuration with mocked services

Environment Variables:
    See the Config class for a complete list of supported environment variables
    and their default values.

Usage:
    from app.config import Config
    
    # Access configuration values
    api_key = Config.OPENAI_API_KEY
    
    # Validate configuration
    Config.validate()
"""

import os
from typing import List, Optional
from dotenv import load_dotenv

load_dotenv()

class Config:
    """Base configuration class for the Voice Assistant application.
    
    This class defines all configuration parameters used throughout the application.
    Values are loaded from environment variables with sensible defaults where
    appropriate. Critical values like API keys must be provided via environment
    variables.
    
    The configuration is organized into logical sections:
    - Flask: Core Flask application settings
    - Server: Network and server configuration
    - AWS: Amazon Web Services credentials and settings
    - Bedrock: AWS Bedrock LLM configuration
    - OpenAI: OpenAI API settings for STT/TTS
    - Redis: Session storage configuration
    - Audio: Audio processing parameters
    - Session: Session management settings
    - CORS: Cross-origin resource sharing settings
    """
    # Flask Configuration
    FLASK_ENV: str = os.getenv('FLASK_ENV', 'development')  # Flask environment (development/production)
    SECRET_KEY: str = os.getenv('SECRET_KEY', 'dev-secret-key')  # Secret key for session encryption
    DEBUG: bool = os.getenv('FLASK_DEBUG', 'False').lower() == 'true'  # Enable Flask debug mode

    # AWS Configuration
    AWS_ACCESS_KEY_ID: Optional[str] = os.getenv('AWS_ACCESS_KEY_ID')  # AWS access key for authentication
    AWS_SECRET_ACCESS_KEY: Optional[str] = os.getenv('AWS_SECRET_ACCESS_KEY')  # AWS secret key for authentication
    AWS_REGION: str = os.getenv('AWS_REGION', 'ap-northeast-2')  # Default AWS region for services
    LLM_AWS_REGION: str = os.getenv('LLM_AWS_REGION', 'us-east-1')  # AWS region for Bedrock LLM (may differ from default)
    
    # Bedrock Configuration
    BEDROCK_MODEL_ID: str = os.getenv('BEDROCK_MODEL_ID', 'us.anthropic.claude-sonnet-4-20250514-v1:0')  # Claude model identifier
    BEDROCK_MAX_TOKENS: int = int(os.getenv('BEDROCK_MAX_TOKENS', 1024))  # Maximum tokens in LLM response
    BEDROCK_TEMPERATURE: float = float(os.getenv('BEDROCK_TEMPERATURE', 0.7))  # LLM temperature (0.0-1.0, higher = more creative)
    
    # OpenAI Configuration
    OPENAI_API_KEY: Optional[str] = os.getenv('OPENAI_API_KEY')  # OpenAI API key for STT/TTS services
    OPENAI_TTS_MODEL: str = os.getenv('OPENAI_TTS_MODEL', 'tts-1')  # Text-to-speech model (tts-1 or tts-1-hd)
    OPENAI_TTS_VOICE: str = os.getenv('OPENAI_TTS_VOICE', 'alloy')  # TTS voice (alloy, echo, fable, onyx, nova, shimmer)
    OPENAI_WHISPER_MODEL: str = os.getenv('OPENAI_WHISPER_MODEL', 'whisper-1')  # Speech-to-text model

    # Server Configuration
    HOST: str = os.getenv('SERVER_HOST', '0.0.0.0')  # Server bind address (0.0.0.0 for all interfaces)
    PORT: int = int(os.getenv('SERVER_PORT', 5000))  # Server port number
    MAX_CONTENT_LENGTH: int = int(os.getenv('MAX_CONTENT_LENGTH', 10 * 1024 * 1024))  # Maximum request size in bytes (default: 10MB)
    
    # Redis Configuration
    REDIS_ENABLED: bool = os.getenv('REDIS_ENABLED', 'false').lower() == 'true'  # Enable Redis for session storage (falls back to in-memory if disabled)
    REDIS_URL: str = os.getenv('REDIS_URL', 'redis://localhost:6379')  # Redis connection URL

    # Audio Configuration
    AUDIO_SAMPLE_RATE: int = int(os.getenv('AUDIO_SAMPLE_RATE', 16000))  # Audio sample rate in Hz (must match client)
    AUDIO_CHUNK_SIZE: int = int(os.getenv('AUDIO_CHUNK_SIZE', 4096))  # Size of audio chunks in bytes
    SILENCE_THRESHOLD: int = int(os.getenv('SILENCE_THRESHOLD', 500))  # RMS threshold for silence detection
    SILENCE_DURATION: float = float(os.getenv('SILENCE_DURATION', 1.5))  # Seconds of silence before processing
    
    # Session Configuration
    SESSION_TIMEOUT: int = int(os.getenv('SESSION_TIMEOUT', 3600))  # Session expiry in seconds (default: 1 hour)
    MAX_CONVERSATION_LENGTH: int = int(os.getenv('MAX_CONVERSATION_LENGTH', 20))  # Maximum conversation history length
    
    # CORS Configuration
    CORS_ORIGINS: List[str] = os.getenv('CORS_ORIGINS', '*').split(',')  # Allowed CORS origins (comma-separated)
    
    # MCP (Model Context Protocol) Configuration
    MCP_ENABLED: bool = os.getenv('MCP_ENABLED', 'false').lower() == 'true'  # Enable MCP integration for tool use
    MCP_CONFIG_FILE: Optional[str] = os.getenv('MCP_CONFIG_FILE', 'mcp_servers.json')  # MCP server configuration file
    MCP_DEFAULT_SERVER: Optional[str] = os.getenv('MCP_DEFAULT_SERVER')  # Default MCP server to use
    
    @classmethod
    def validate(cls) -> bool:
        """Validate required configuration parameters.
        
        Checks that all required configuration values are present and valid.
        This method should be called during application startup to ensure
        the environment is properly configured.
        
        Returns:
            bool: True if configuration is valid
            
        Raises:
            ValueError: If required configuration is missing or invalid
        """
        errors: List[str] = []
        
        # Validate required API keys
        if not cls.OPENAI_API_KEY:
            errors.append("OPENAI_API_KEY is required for STT/TTS functionality")
        
        if not cls.AWS_ACCESS_KEY_ID or not cls.AWS_SECRET_ACCESS_KEY:
            errors.append("AWS credentials (AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY) are required for Bedrock LLM")
        
        # Validate numeric ranges
        if cls.BEDROCK_TEMPERATURE < 0 or cls.BEDROCK_TEMPERATURE > 1:
            errors.append("BEDROCK_TEMPERATURE must be between 0.0 and 1.0")
            
        if cls.AUDIO_SAMPLE_RATE not in [8000, 16000, 24000, 48000]:
            errors.append("AUDIO_SAMPLE_RATE should be 8000, 16000, 24000, or 48000 Hz")
            
        if errors:
            raise ValueError(f"Configuration errors: {'; '.join(errors)}")
        
        return True


class DevelopmentConfig(Config):
    """Development environment configuration.
    
    Inherits all settings from Config with development-specific overrides.
    Enables debug mode for detailed error messages and auto-reloading.
    """
    DEBUG: bool = True
    

class ProductionConfig(Config):
    """Production environment configuration.
    
    Inherits all settings from Config with production-specific overrides.
    Disables debug mode for security and performance.
    """
    DEBUG: bool = False
    

class TestConfig(Config):
    """Test environment configuration.
    
    Provides a configuration suitable for running tests without requiring
    real API keys or external services. All external service calls should
    be mocked in tests.
    """
    TESTING: bool = True
    DEBUG: bool = True
    SECRET_KEY: str = 'test-secret-key'
    
    # Test API keys - these won't work but allow tests to run
    OPENAI_API_KEY: str = 'test-openai-key'  # Mock OpenAI key for testing
    AWS_ACCESS_KEY_ID: str = 'test-aws-key'  # Mock AWS access key for testing
    AWS_SECRET_ACCESS_KEY: str = 'test-aws-secret'  # Mock AWS secret for testing
    
    # Disable external services for testing
    REDIS_ENABLED: bool = False  # Always use in-memory storage for tests
    
    # Test-specific configurations
    SESSION_TIMEOUT: int = 600  # Shorter timeout (10 minutes) for test sessions
    MAX_CONVERSATION_LENGTH: int = 5  # Smaller conversation history for tests
    AUDIO_SAMPLE_RATE: int = 8000  # Lower sample rate for faster test execution
    SILENCE_DURATION: float = 0.5  # Shorter silence detection for responsive tests
    
    @classmethod
    def validate(cls) -> bool:
        """Skip validation for test configuration.
        
        Test configuration uses mock values that would fail normal validation.
        Tests should mock external services rather than making real API calls.
        
        Returns:
            bool: Always returns True for test configuration
        """
        return True


# Configuration mapping for different environments
# Access via: config[environment_name]
config: dict[str, type[Config]] = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestConfig,
    'default': DevelopmentConfig  # Fallback configuration
}