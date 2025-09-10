#!/usr/bin/env python
"""
Voice Assistant Application Entry Point

This script starts the Flask application with SocketIO support.
For production, use gunicorn with eventlet worker instead.
"""

import os
import sys
import logging
from app import create_app, socketio

logger = logging.getLogger(__name__)

def main():
    """Main entry point for the application."""
    # Determine environment
    env = os.getenv('FLASK_ENV', 'development')
    
    # Create application
    app = create_app(env)
    
    # Get configuration
    host = app.config.get('HOST', '0.0.0.0')
    port = app.config.get('PORT', 5000)
    debug = app.config.get('DEBUG', False)
    
    logger.info(f"Starting Voice Assistant in {env} mode")
    logger.info(f"Server running on http://{host}:{port}")
    
    try:
        # Run with SocketIO
        socketio.run(
            app,
            host=host,
            port=port,
            debug=debug,
            use_reloader=debug,
            log_output=True,
            allow_unsafe_werkzeug=True  # For development only
        )
    except KeyboardInterrupt:
        logger.info("Server shutdown requested")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Server error: {e}")
        sys.exit(1)

if __name__ == '__main__':
    main()