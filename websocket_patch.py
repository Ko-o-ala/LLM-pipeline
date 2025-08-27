"""
WebSocket streaming optimization patch for real-time audio delivery.

This module provides fixes for TCP buffering and eventlet issues that cause
audio chunks to be delivered in batches instead of streaming smoothly.
"""

import socket
import logging
from flask_socketio import SocketIO

logger = logging.getLogger(__name__)

def configure_socket_for_streaming(socketio_instance: SocketIO):
    """
    Configure Socket.IO for real-time streaming by disabling TCP buffering.
    
    Args:
        socketio_instance: The Flask-SocketIO instance to configure
    """
    try:
        # Access the underlying socket through engineio
        if hasattr(socketio_instance, 'server') and hasattr(socketio_instance.server, 'eio'):
            eio = socketio_instance.server.eio
            
            # Configure all connected sockets
            for sid, socket_data in eio.sockets.items():
                if hasattr(socket_data, 'ws') and socket_data.ws:
                    # Get the underlying socket
                    raw_socket = socket_data.ws.sock
                    
                    # Disable Nagle's algorithm for immediate packet transmission
                    raw_socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    
                    # Set socket to non-blocking mode for better streaming
                    raw_socket.setblocking(0)
                    
                    logger.info(f"Configured socket {sid} for streaming")
    except Exception as e:
        logger.warning(f"Could not configure socket for streaming: {e}")

def emit_with_flush(socketio_instance, event, data, room=None, namespace='/'):
    """
    Emit a Socket.IO event and immediately flush the connection.
    
    This ensures that each audio chunk is sent immediately without buffering.
    
    Args:
        socketio_instance: The Socket.IO instance
        event: Event name
        data: Data to emit
        room: Target room/session ID
        namespace: Socket.IO namespace
    """
    import eventlet
    
    # Emit the event
    socketio_instance.emit(event, data, room=room, namespace=namespace)
    
    # Force eventlet to yield and flush
    eventlet.sleep(0)  # Yield to eventlet scheduler
    
    # Try to flush the underlying socket if possible
    try:
        if hasattr(socketio_instance, 'server'):
            server = socketio_instance.server
            if room and hasattr(server, 'manager'):
                # Get the socket for this session
                socket_data = server.manager.get_socket(room, namespace)
                if socket_data and hasattr(socket_data, 'queue'):
                    # Flush any queued data
                    socket_data.queue.flush()
    except Exception:
        pass  # Silently fail if we can't flush

def optimize_audio_streaming(socketio_instance):
    """
    Apply all optimizations for audio streaming.
    
    Args:
        socketio_instance: The Flask-SocketIO instance
    """
    # Configure Socket.IO settings for low latency
    if hasattr(socketio_instance, 'server'):
        server = socketio_instance.server
        
        # Reduce ping interval for more responsive connection
        server.ping_interval = 10  # seconds
        server.ping_timeout = 30   # seconds
        
        # Disable compression for audio data (already compressed as MP3)
        if hasattr(server, 'compression_threshold'):
            server.compression_threshold = float('inf')  # Never compress
        
        logger.info("Applied Socket.IO streaming optimizations")