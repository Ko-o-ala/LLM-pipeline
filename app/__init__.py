from flask import Flask
from flask_socketio import SocketIO
from flask_cors import CORS
import os
import logging
import sys

# Configure comprehensive logging
def setup_logging():
    """Set up detailed logging configuration."""
    # Create formatters with consistent timestamp format
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Create console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    console_handler.setFormatter(detailed_formatter)
    
    # Create file handler for detailed logs
    file_handler = logging.FileHandler('app_debug.log')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(detailed_formatter)
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    # Clear any existing handlers to avoid duplicates
    root_logger.handlers.clear()
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)
    
    # Configure specific loggers
    loggers = [
        '__main__',
        'app.websocket_handlers',
        'app.audio_buffer',
        'app.voice_processor',
        'app.speech_service',
        'app.llm_service',
        'app.kooala_service',
        'socketio',
        'engineio',
        'werkzeug',
        'eventlet.wsgi'
    ]
    
    for logger_name in loggers:
        logger = logging.getLogger(logger_name)
        logger.setLevel(logging.DEBUG)
    
    # Apply the same formatter to werkzeug's existing handlers
    werkzeug_logger = logging.getLogger('werkzeug')
    for handler in werkzeug_logger.handlers:
        handler.setFormatter(detailed_formatter)
    
    # Reduce noise from external libraries
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    logging.getLogger('requests').setLevel(logging.WARNING)
    logging.getLogger('engineio').setLevel(logging.WARNING)
    logging.getLogger('engineio.server').setLevel(logging.WARNING)
    logging.getLogger('socketio.server').setLevel(logging.WARNING)
    logging.getLogger('openai').setLevel(logging.WARNING)

    logging.getLogger('botocore').setLevel(logging.INFO)
    logging.getLogger('boto3').setLevel(logging.INFO)

    logging.getLogger('app.speech_service').setLevel(logging.INFO)
    logging.getLogger('app.voice_processor').setLevel(logging.INFO)
    logging.getLogger('app.websocket_handlers').setLevel(logging.INFO)



setup_logging()

socketio = SocketIO()

logger = logging.getLogger(__name__)


def create_app(config_name='default'):
    """Application factory pattern."""
    # Get the parent directory (project root)
    template_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'templates'))
    static_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'static'))

    app = Flask(__name__,
                template_folder=template_dir,
                static_folder=static_dir)

    # Load configuration
    from .config import config
    app.config.from_object(config[config_name])

    # Prepare CORS origins for Socket.IO
    cors_origins = app.config['CORS_ORIGINS']
    if isinstance(cors_origins, str):
        cors_origins = [cors_origins]
    elif isinstance(cors_origins, list):
        cors_origins = cors_origins.copy()
    else:
        cors_origins = []

    logger.info(f"CORS origins set to: {cors_origins}")

    # Initialize extensions
    CORS(app, origins=app.config['CORS_ORIGINS'])
    socketio.init_app(app,
                      cors_allowed_origins=cors_origins,
                      async_mode='threading',
                      max_http_buffer_size=app.config['MAX_CONTENT_LENGTH'],
                      ping_timeout=60,
                      ping_interval=25,
                      logger=True,
                      engineio_logger=True)

    logger.info(f"Socket.IO max HTTP buffer size: {app.config['MAX_CONTENT_LENGTH']} bytes")

    # Register blueprints/routes
    from .main import main_bp
    app.register_blueprint(main_bp)

    # Register WebSocket handlers
    from . import websocket_handlers

    return app