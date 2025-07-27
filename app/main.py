import os
import logging
from flask import Blueprint, render_template, jsonify, current_app
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Create blueprint
main_bp = Blueprint('main', __name__)

@main_bp.route('/')
def index():
    """Serve the main application page."""
    return render_template('index.html')

@main_bp.route('/health')
def health_check():
    """Health check endpoint."""
    try:
        # Basic health checks
        health_status = {
            'status': 'healthy',
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'service': 'voice-assistant',
            'checks': {
                'flask': 'ok',
                'config': 'ok' if current_app.config.get('OPENAI_API_KEY') else 'missing',
                'aws': 'ok' if current_app.config.get('AWS_ACCESS_KEY_ID') else 'missing'
            }
        }
        
        # Check Redis if enabled
        if current_app.config.get('REDIS_ENABLED'):
            try:
                import redis
                r = redis.from_url(current_app.config['REDIS_URL'])
                r.ping()
                health_status['checks']['redis'] = 'ok'
            except Exception as e:
                health_status['checks']['redis'] = f'error: {str(e)}'
                health_status['status'] = 'degraded'
        
        return jsonify(health_status), 200 if health_status['status'] == 'healthy' else 503
        
    except Exception as e:
        logger.error(f"Health check failed: {str(e)}")
        return jsonify({
            'status': 'unhealthy',
            'error': str(e),
            'timestamp': datetime.now(timezone.utc).isoformat()
        }), 503

@main_bp.route('/config/status')
def config_status():
    """Check configuration status (development only)."""
    if not current_app.debug:
        return jsonify({'error': 'Not available in production'}), 403
    
    config_items = {
        'Flask Environment': current_app.config.get('FLASK_ENV'),
        'OpenAI API Key': 'Set' if current_app.config.get('OPENAI_API_KEY') else 'Not Set',
        'AWS Credentials': 'Set' if current_app.config.get('AWS_ACCESS_KEY_ID') else 'Not Set',
        'Redis Enabled': current_app.config.get('REDIS_ENABLED'),
        'Audio Sample Rate': current_app.config.get('AUDIO_SAMPLE_RATE'),
        'Max Conversation Length': current_app.config.get('MAX_CONVERSATION_LENGTH')
    }
    
    return jsonify(config_items)

@main_bp.route('/test/websocket')
def test_websocket():
    """WebSocket ping/pong test page (development only)."""
    if not current_app.debug:
        return jsonify({'error': 'Test page not available in production'}), 403
    
    return render_template('test_websocket.html')

@main_bp.errorhandler(404)
def not_found(error):
    """Handle 404 errors."""
    return jsonify({'error': 'Not found'}), 404

@main_bp.errorhandler(500)
def internal_error(error):
    """Handle 500 errors."""
    logger.error(f"Internal error: {str(error)}")
    return jsonify({'error': 'Internal server error'}), 500