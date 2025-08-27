import os
import logging
from flask import Blueprint, render_template, jsonify, current_app, request
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# Create blueprint
main_bp = Blueprint('main', __name__)

@main_bp.route('/')
def index():
    """Serve the main application page."""
    return render_template('index.html')

@main_bp.route('/embedded')
def embedded():
    """Serve the embedded client page for IoT/embedded devices."""
    return render_template('embedded.html')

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

@main_bp.route('/api/dev/sessions')
def get_active_sessions():
    """Get list of active WebSocket sessions for testing."""
    if not current_app.debug:
        return jsonify({'error': 'Not available in production'}), 403
    
    try:
        from .websocket_handlers import session_manager
        
        # Get all active sessions
        all_sessions = []
        session_data = session_manager.sessions if hasattr(session_manager, 'sessions') else {}
        
        for session_id, session in session_data.items():
            session_info = {
                'id': session_id,
                'connected_at': session.get('created_at', 0),
                'user_name': session.get('user_info', {}).get('user_name', 'Unknown'),
                'packet_count': session.get('packet_count', 0),
                'total_bytes': session.get('total_bytes', 0),
                'last_activity': session.get('last_activity', 0)
            }
            all_sessions.append(session_info)
        
        return jsonify({
            'sessions': all_sessions,
            'total': len(all_sessions)
        })
        
    except Exception as e:
        logger.error(f"Error getting sessions: {str(e)}")
        return jsonify({'error': str(e)}), 500

@main_bp.route('/api/dev/disconnect-all/silent', methods=['GET', 'POST'])
def disconnect_all_sessions_silent():
    """Disconnect all active WebSocket sessions for testing."""
    if not current_app.debug:
        return jsonify({'error': 'Not available in production'}), 403
    
    try:
        from .websocket_handlers import server_initiated_disconnect, session_manager
        
        # Get all active sessions
        session_data = session_manager.sessions if hasattr(session_manager, 'sessions') else {}
        session_ids = list(session_data.keys())
        
        if not session_ids:
            return jsonify({
                'message': 'No active sessions to disconnect',
                'disconnected': 0
            })

        # Disconnect all sessions
        disconnected_count = 0
        reason = "silent"
        message = "User got silent"

        for session_id in session_ids:
            try:
                server_initiated_disconnect(session_id, reason, message)
                disconnected_count += 1
                logger.info(f"Dev test: Disconnected session {session_id} - reason: {reason}")
            except Exception as e:
                logger.error(f"Failed to disconnect session {session_id}: {str(e)}")

        return jsonify({
            'message': f'Triggered disconnect for {disconnected_count} sessions',
            'disconnected': disconnected_count,
            'reason': reason
        })

    except Exception as e:
        logger.error(f"Error disconnecting all sessions: {str(e)}")
        return jsonify({'error': str(e)}), 500

@main_bp.route('/api/dev/disconnect-all/sound', methods=['GET', 'POST'])
def disconnect_all_sessions_sound():
    """Disconnect all active WebSocket sessions for testing."""
    if not current_app.debug:
        return jsonify({'error': 'Not available in production'}), 403

    try:
        from .websocket_handlers import server_initiated_disconnect, session_manager

        # Get all active sessions
        session_data = session_manager.sessions if hasattr(session_manager, 'sessions') else {}
        session_ids = list(session_data.keys())

        if not session_ids:
            return jsonify({
                'message': 'No active sessions to disconnect',
                'disconnected': 0
            })

        # Disconnect all sessions
        disconnected_count = 0
        reason = "sound"
        message = "User demanded sound mode"

        for session_id in session_ids:
            try:
                server_initiated_disconnect(session_id, reason, message)
                disconnected_count += 1
                logger.info(f"Dev test: Disconnected session {session_id} - reason: {reason}")
            except Exception as e:
                logger.error(f"Failed to disconnect session {session_id}: {str(e)}")

        return jsonify({
            'message': f'Triggered disconnect for {disconnected_count} sessions',
            'disconnected': disconnected_count,
            'reason': reason
        })

    except Exception as e:
        logger.error(f"Error disconnecting all sessions: {str(e)}")
        return jsonify({'error': str(e)}), 500

@main_bp.errorhandler(404)
def not_found(error):
    """Handle 404 errors."""
    return jsonify({'error': 'Not found', 'message': str(error)}), 404

@main_bp.errorhandler(500)
def internal_error(error):
    """Handle 500 errors."""
    logger.error(f"Internal error: {str(error)}")
    return jsonify({'error': 'Internal server error', 'message': str(error)}), 500