class EmbeddedVoiceClient {
    constructor() {
        this.socket = null;
        this.mediaRecorder = null;
        this.audioContext = null;
        this.analyser = null;
        this.microphone = null;
        this.isRecording = false;
        this.isConnected = false;
        this.sessionId = null;
        
        // Audio settings
        this.sampleRate = 24000;
        this.channels = 1;
        
        // Voice Activity Detection (VAD)
        this.vadActive = false;
        this.silenceTimer = null;
        this.silenceDuration = 3000; // 3 seconds of silence to stop recording
        this.noiseThreshold = 30; // Adjustable based on environment
        this.vadCheckInterval = 100; // Check every 100ms
        this.vadIntervalId = null;
        
        // Audio playback
        this.playbackContext = null;
        this.gainNode = null;
        this.nextStartTime = 0;
        this.isStreamingActive = false;
        this.volume = 0.8;
        
        // JWT token for authentication
        this.jwtToken = null;
        
        // Request tracking
        this.currentRecordingId = null;
        
        this.init();
    }

    async init() {
        console.log('[EMBEDDED] Initializing embedded voice client');
        await this.requestMicrophonePermission();
        this.setupAudioPlaybackContext();
        
        // Auto-connect if JWT token is available
        if (this.jwtToken) {
            this.connectWebSocket();
        }
    }

    setJwtToken(token) {
        this.jwtToken = token;
        console.log('[EMBEDDED] JWT token configured');
    }

    async requestMicrophonePermission() {
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ 
                audio: {
                    sampleRate: 24000,
                    channelCount: 1,
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true
                }
            });
            
            this.audioContext = new (window.AudioContext || window.webkitAudioContext)();
            this.analyser = this.audioContext.createAnalyser();
            this.microphone = this.audioContext.createMediaStreamSource(stream);
            this.microphone.connect(this.analyser);
            
            this.analyser.fftSize = 256;
            this.analyser.smoothingTimeConstant = 0.8;
            
            this.mediaRecorder = new MediaRecorder(stream, {
                mimeType: 'audio/webm;codecs=opus'
            });
            
            this.mediaRecorder.ondataavailable = (event) => {
                if (event.data.size > 0) {
                    this.sendAudioChunk(event.data);
                }
            };
            
            this.mediaRecorder.onstop = () => {
                this.socket.emit('stop_recording');
                console.log('[EMBEDDED] Sent stop_recording event');
            };
            
            console.log('[EMBEDDED] Microphone ready');
            
            // Start VAD monitoring
            this.startVoiceActivityDetection();
            
        } catch (error) {
            console.error('[EMBEDDED] Error accessing microphone:', error);
        }
    }

    setupAudioPlaybackContext() {
        this.playbackContext = new (window.AudioContext || window.webkitAudioContext)({
            sampleRate: this.sampleRate
        });
        
        this.gainNode = this.playbackContext.createGain();
        this.gainNode.gain.value = this.volume;
        this.gainNode.connect(this.playbackContext.destination);
        
        console.log('[EMBEDDED] Audio playback context initialized');
    }

    connectWebSocket() {
        if (!this.jwtToken) {
            console.error('[EMBEDDED] Cannot connect without JWT token');
            return;
        }

        const socketOptions = {
            reconnection: true,
            reconnectionAttempts: 10,
            reconnectionDelay: 1000,
            reconnectionDelayMax: 30000,
            timeout: 10000,
            transports: ['websocket'],
            upgrade: false,
            query: {
                jwt: this.jwtToken
            }
        };

        this.socket = io(socketOptions);
        
        this.socket.on('connect', () => {
            this.isConnected = true;
            console.log('[EMBEDDED] Connected to server');
            console.log('[EMBEDDED] Socket ID:', this.socket.id);
        });
        
        this.socket.on('disconnect', () => {
            this.isConnected = false;
            console.log('[EMBEDDED] Disconnected from server');
            this.stopAudioStreaming();
        });
        
        this.socket.on('connected', (data) => {
            this.sessionId = data.session_id;
            console.log('[EMBEDDED] Session established:', this.sessionId);
            
            if (data.config && data.config.rate_limits) {
                console.log('[EMBEDDED] Rate limits:', JSON.stringify(data.config.rate_limits));
            }
        });
        
        this.socket.on('transcription', (data) => {
            console.log('[EMBEDDED] User said:', data.text);
        });
        
        this.socket.on('assistant_response', (data) => {
            console.log('[EMBEDDED] Assistant response:', data.text);
        });
        
        this.socket.on('audio_response', (data) => {
            console.log('[EMBEDDED] Received audio response');
            this.handleMP3AudioChunk(data);
        });
        
        this.socket.on('error', (data) => {
            console.error('[EMBEDDED] Server error:', data.error);
            if (data.type === 'rate_limit') {
                console.warn('[EMBEDDED] Rate limit hit - remaining:', data.remaining);
            }
        });
        
        this.socket.on('server_disconnect', (data) => {
            console.log('[EMBEDDED] Server disconnect - Reason:', data.reason, 'Message:', data.message);
            this.handleServerDisconnect(data);
        });
        
        this.socket.on('state_change', (data) => {
            console.log('[EMBEDDED] State change:', data.state);
        });
        
        this.socket.on('audio_received', (data) => {
            console.log('[EMBEDDED] Audio chunk acknowledged');
        });
        
        this.socket.on('recording_stopped', (data) => {
            console.log('[EMBEDDED] Recording stopped - Stats:', data);
        });
        
        this.socket.on('assistant_interrupted', () => {
            console.log('[EMBEDDED] Assistant interrupted by user');
        });
    }

    startVoiceActivityDetection() {
        console.log('[EMBEDDED] Starting voice activity detection');
        
        this.vadIntervalId = setInterval(() => {
            if (!this.analyser) return;
            
            const bufferLength = this.analyser.frequencyBinCount;
            const dataArray = new Uint8Array(bufferLength);
            this.analyser.getByteFrequencyData(dataArray);
            
            // Calculate average volume
            const average = dataArray.reduce((a, b) => a + b, 0) / bufferLength;
            
            // Check if voice is detected
            if (average > this.noiseThreshold) {
                this.handleVoiceDetected();
            } else {
                this.handleSilenceDetected();
            }
        }, this.vadCheckInterval);
    }

    handleVoiceDetected() {
        // Clear silence timer if it exists
        if (this.silenceTimer) {
            clearTimeout(this.silenceTimer);
            this.silenceTimer = null;
        }
        
        // Start recording if not already recording
        if (!this.isRecording && this.isConnected) {
            this.startRecording();
        }
        
        // If assistant is speaking, interrupt it
        if (this.isStreamingActive) {
            console.log('[EMBEDDED] User speaking - interrupting assistant');
            this.socket.emit('interrupt_assistant');
            this.stopAudioStreaming();
        }
    }

    handleSilenceDetected() {
        // Only start silence timer if we're recording
        if (this.isRecording && !this.silenceTimer) {
            this.silenceTimer = setTimeout(() => {
                console.log('[EMBEDDED] Silence detected for 3 seconds - stopping recording');
                this.stopRecording();
            }, this.silenceDuration);
        }
    }

    startRecording() {
        if (!this.isConnected || !this.mediaRecorder || this.isRecording) {
            return;
        }

        // Stop any ongoing audio playback
        this.stopAudioStreaming();

        this.isRecording = true;
        this.currentRecordingId = `rec_${Date.now()}`;
        
        console.log('[EMBEDDED] Starting recording - ID:', this.currentRecordingId);
        
        this.mediaRecorder.start(100); // Send chunks every 100ms
    }

    stopRecording() {
        if (!this.isRecording) {
            return;
        }

        this.isRecording = false;
        
        // Clear silence timer
        if (this.silenceTimer) {
            clearTimeout(this.silenceTimer);
            this.silenceTimer = null;
        }
        
        console.log('[EMBEDDED] Stopping recording');
        this.mediaRecorder.stop();
    }

    sendAudioChunk(blob) {
        if (!this.isConnected) {
            console.warn('[EMBEDDED] Cannot send audio - not connected');
            return;
        }
        
        const packet = {
            audio: blob,
            format: 'webm',
            language: 'en',
            timestamp: Date.now(),
            size: blob.size
        };
        
        console.log('[EMBEDDED] Sending audio chunk -', blob.size, 'bytes');
        
        this.socket.emit('audio_stream', packet, (ack) => {
            console.log('[EMBEDDED] Audio chunk acknowledged:', ack);
        });
    }

    handleMP3AudioChunk(data) {
        if (data.chunk_type === 'stream_start') {
            console.log('[EMBEDDED] MP3 stream starting');
            this.initMP3Streaming();
            return;
        }
        
        if (data.chunk_type === 'stream_complete') {
            console.log('[EMBEDDED] MP3 stream complete');
            this.finalizeMP3Streaming();
            return;
        }

        if (data.chunk_type === 'mp3_bytes') {
            this.streamMP3Chunk(data.audio);
            return;
        }

        console.warn('[EMBEDDED] Unexpected chunk type:', data.chunk_type);
    }

    initMP3Streaming() {
        if (this.playbackContext.state === 'suspended') {
            this.playbackContext.resume();
        }
        
        this.isStreamingActive = true;
        this.nextStartTime = this.playbackContext.currentTime;
        
        console.log('[EMBEDDED] MP3 streaming initialized');
    }

    streamMP3Chunk(mp3Bytes) {
        if (!this.isStreamingActive) {
            this.initMP3Streaming();
        }
        
        console.log('[EMBEDDED] Processing MP3 chunk -', mp3Bytes.byteLength, 'bytes');
        
        this.playbackContext.decodeAudioData(
            mp3Bytes.slice(),
            (audioBuffer) => {
                this.scheduleAudioBuffer(audioBuffer);
            },
            (error) => {
                console.error('[EMBEDDED] Error decoding MP3:', error);
            }
        );
    }

    scheduleAudioBuffer(audioBuffer) {
        const source = this.playbackContext.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(this.gainNode);
        
        const startTime = Math.max(this.nextStartTime, this.playbackContext.currentTime);
        source.start(startTime);
        
        this.nextStartTime = startTime + audioBuffer.duration;
        
        source.onended = () => {
            source.disconnect();
        };
    }

    finalizeMP3Streaming() {
        this.isStreamingActive = false;
        console.log('[EMBEDDED] MP3 streaming finalized');
    }

    stopAudioStreaming() {
        console.log('[EMBEDDED] Stopping audio streaming');
        this.isStreamingActive = false;
        
        if (this.playbackContext) {
            this.playbackContext.suspend();
        }
    }
    
    handleServerDisconnect(data) {
        console.log('[EMBEDDED] Server disconnect handler - Reason:', data.reason);
        
        // Stop recording if active
        if (this.isRecording) {
            this.stopRecording();
        }
        
        // Stop audio playback
        this.stopAudioStreaming();
        
        // Handle special 'sound' reason
        if (data.reason === 'sound') {
            console.log('[EMBEDDED] Disconnect due to sound detection');
            // Play alert sound or trigger GPIO for physical indicator
            this.playAlertSound();
            
            // Custom hook for sound-based disconnect
            if (typeof window.onSoundDisconnect === 'function') {
                window.onSoundDisconnect(data);
            }
        }
        
        // Log session statistics if available
        if (data.session_stats) {
            const stats = data.session_stats;
            console.log('[EMBEDDED] Session stats:');
            console.log('  Duration:', Math.round(stats.session_duration), 'seconds');
            console.log('  Packets:', stats.packet_count);
            console.log('  Bytes:', stats.total_bytes);
        }
        
        // Disable reconnection for certain reasons
        if (['authentication_expired', 'rate_limit_exceeded', 'sound'].includes(data.reason)) {
            this.socket.disconnect();
            this.socket.io.reconnection(false);
            console.log('[EMBEDDED] Automatic reconnection disabled');
        }
    }
    
    playAlertSound() {
        // Create a simple beep sound using Web Audio API
        if (!this.playbackContext) return;
        
        const oscillator = this.playbackContext.createOscillator();
        const gainNode = this.playbackContext.createGain();
        
        oscillator.connect(gainNode);
        gainNode.connect(this.playbackContext.destination);
        
        oscillator.frequency.value = 1000; // 1kHz tone
        gainNode.gain.value = 0.3;
        
        oscillator.start();
        oscillator.stop(this.playbackContext.currentTime + 0.2); // 200ms beep
        
        console.log('[EMBEDDED] Alert sound played');
    }

    sendTextInput(text) {
        if (!this.isConnected) {
            console.error('[EMBEDDED] Cannot send text - not connected');
            return;
        }
        
        // Stop any ongoing audio
        this.stopAudioStreaming();
        
        this.socket.emit('text_input', { text: text });
        console.log('[EMBEDDED] Sent text input:', text);
    }

    disconnect() {
        console.log('[EMBEDDED] Disconnecting client');
        
        // Stop VAD
        if (this.vadIntervalId) {
            clearInterval(this.vadIntervalId);
            this.vadIntervalId = null;
        }
        
        // Stop recording
        if (this.isRecording) {
            this.stopRecording();
        }
        
        // Disconnect socket
        if (this.socket) {
            this.socket.disconnect();
        }
        
        // Close audio contexts
        if (this.audioContext) {
            this.audioContext.close();
        }
        if (this.playbackContext) {
            this.playbackContext.close();
        }
    }

    // Configuration methods
    setVolume(volume) {
        this.volume = Math.max(0, Math.min(1, volume));
        if (this.gainNode) {
            this.gainNode.gain.value = this.volume;
        }
        console.log('[EMBEDDED] Volume set to:', this.volume);
    }

    setSilenceDuration(ms) {
        this.silenceDuration = ms;
        console.log('[EMBEDDED] Silence duration set to:', ms, 'ms');
    }

    setNoiseThreshold(threshold) {
        this.noiseThreshold = threshold;
        console.log('[EMBEDDED] Noise threshold set to:', threshold);
    }
}

// Initialize when loaded
let embeddedClient = null;

if (typeof window !== 'undefined') {
    // Browser/embedded environment
    window.EmbeddedVoiceClient = EmbeddedVoiceClient;
    
    // Auto-initialize if JWT token is in URL params or environment
    document.addEventListener('DOMContentLoaded', () => {
        embeddedClient = new EmbeddedVoiceClient();
        
        // Example: Get JWT from URL params
        const urlParams = new URLSearchParams(window.location.search);
        const jwt = urlParams.get('jwt');
        if (jwt) {
            embeddedClient.setJwtToken(jwt);
            embeddedClient.connectWebSocket();
        }
        
        // Expose to global scope for debugging
        window.embeddedClient = embeddedClient;
        
        console.log('[EMBEDDED] Voice client initialized with automatic voice detection');
    });
}

// Export for Node.js/module environments
if (typeof module !== 'undefined' && module.exports) {
    module.exports = EmbeddedVoiceClient;
}