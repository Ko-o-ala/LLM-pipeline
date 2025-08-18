#!/usr/bin/env python3
"""
Test script to verify streaming audio latency improvements.
Measures the time from audio chunk reception to playback.
"""

import time
import json
import socketio
import logging
from typing import Dict, Any

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)

class StreamingLatencyTester:
    def __init__(self):
        self.sio = socketio.Client()
        self.connected = False
        self.stream_start_time = None
        self.first_chunk_time = None
        self.last_chunk_time = None
        self.chunk_count = 0
        self.total_bytes = 0
        
        # Register event handlers
        self.sio.on('connect', self.on_connect)
        self.sio.on('disconnect', self.on_disconnect)
        self.sio.on('connected', self.on_connected)
        self.sio.on('audio_response', self.on_audio_response)
        self.sio.on('assistant_response', self.on_assistant_response)
        self.sio.on('error', self.on_error)
    
    def on_connect(self):
        logger.info("Connected to server")
        self.connected = True
    
    def on_disconnect(self):
        logger.info("Disconnected from server")
        self.connected = False
    
    def on_connected(self, data):
        logger.info(f"Session established: {data.get('session_id', 'unknown')}")
    
    def on_audio_response(self, data):
        """Track audio chunk reception for latency measurement."""
        current_time = time.time()
        
        if data.get('chunk_type') == 'stream_start':
            self.stream_start_time = current_time
            self.chunk_count = 0
            self.total_bytes = 0
            logger.info("🎵 Audio stream started")
            
        elif data.get('chunk_type') == 'stream_complete':
            if self.stream_start_time:
                total_time = current_time - self.stream_start_time
                logger.info(f"🎵 Audio stream complete:")
                logger.info(f"  - Total streaming time: {total_time:.3f}s")
                logger.info(f"  - Chunks received: {self.chunk_count}")
                logger.info(f"  - Total bytes: {self.total_bytes}")
                if self.first_chunk_time:
                    time_to_first_chunk = self.first_chunk_time - self.stream_start_time
                    logger.info(f"  - Time to first chunk: {time_to_first_chunk:.3f}s")
                logger.info(f"  - Average chunk size: {self.total_bytes / max(1, self.chunk_count):.0f} bytes")
                
        elif data.get('chunk_type') in ['mp3_bytes', 'mp3_base64']:
            self.chunk_count += 1
            chunk_size = data.get('chunk_size', 0)
            self.total_bytes += chunk_size
            
            if self.chunk_count == 1:
                self.first_chunk_time = current_time
                if self.stream_start_time:
                    latency = current_time - self.stream_start_time
                    logger.info(f"⚡ First audio chunk received - Latency: {latency:.3f}s")
            
            if self.chunk_count % 10 == 0:
                logger.info(f"  Chunk {self.chunk_count}: {chunk_size} bytes")
            
            self.last_chunk_time = current_time
    
    def on_assistant_response(self, data):
        text = data.get('text', '')
        logger.info(f"💬 Assistant response: {text[:100]}...")
    
    def on_error(self, data):
        logger.error(f"Error: {data}")
    
    def test_text_to_speech_latency(self):
        """Test the latency of text-to-speech streaming."""
        logger.info("\n" + "="*60)
        logger.info("Testing Text-to-Speech Streaming Latency")
        logger.info("="*60)
        
        # Connect to server
        logger.info("Connecting to server...")
        self.sio.connect('http://localhost:5000')
        time.sleep(1)  # Wait for connection
        
        if not self.connected:
            logger.error("Failed to connect to server")
            return
        
        # Send text input
        test_text = "Hello! This is a test of the streaming audio system. The quick brown fox jumps over the lazy dog."
        logger.info(f"Sending text: {test_text}")
        
        start_time = time.time()
        self.sio.emit('text_input', {'text': test_text})
        
        # Wait for streaming to complete
        logger.info("Waiting for audio streaming to complete...")
        time.sleep(10)  # Wait for response and streaming
        
        # Disconnect
        self.sio.disconnect()
        
        logger.info("\n" + "="*60)
        logger.info("Test Complete")
        logger.info("="*60)
        
    def test_multiple_chunks(self):
        """Test with a longer text to generate more audio chunks."""
        logger.info("\n" + "="*60)
        logger.info("Testing with Longer Text (More Chunks)")
        logger.info("="*60)
        
        # Connect to server
        logger.info("Connecting to server...")
        self.sio.connect('http://localhost:5000')
        time.sleep(1)
        
        if not self.connected:
            logger.error("Failed to connect to server")
            return
        
        # Send longer text
        long_text = """
        The streaming audio system has been optimized for minimal latency. 
        Instead of buffering the entire audio stream before playback, 
        the new implementation plays audio chunks as soon as they arrive. 
        This results in a much more responsive user experience, 
        with the assistant's voice starting almost immediately after processing begins.
        The key improvements include direct chunk-to-playback pipeline, 
        minimal buffering of only one chunk, and efficient memory management.
        """
        
        logger.info(f"Sending longer text ({len(long_text)} characters)")
        
        start_time = time.time()
        self.sio.emit('text_input', {'text': long_text.strip()})
        
        # Wait for streaming to complete
        logger.info("Waiting for audio streaming to complete...")
        time.sleep(15)  # Wait longer for more chunks
        
        # Disconnect
        self.sio.disconnect()
        
        logger.info("\n" + "="*60)
        logger.info("Test Complete")
        logger.info("="*60)

def main():
    tester = StreamingLatencyTester()
    
    # Test 1: Basic latency test
    tester.test_text_to_speech_latency()
    time.sleep(2)
    
    # Test 2: Multiple chunks test
    tester.test_multiple_chunks()

if __name__ == "__main__":
    main()