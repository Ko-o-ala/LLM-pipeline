class VoiceClient {
    constructor() {
        this.socket = null;
        this.mediaRecorder = null;
        this.audioContext = null;
        this.analyser = null;
        this.microphone = null;
        this.isRecording = false;
        this.isConnected = false;
        this.sessionId = null;
        this.audioChunks = [];
        
        // Recording mode
        this.recordingMode = 'push-to-talk';
        this.isVoiceActivationActive = false;
        
        // Audio settings
        this.currentVoice = 'alloy';
        this.currentLanguage = 'en';
        this.volume = 0.8;
        
        // Audio visualization
        this.canvas = null;
        this.canvasCtx = null;
        this.animationId = null;
        
        // Web Audio API for MP3 streaming
        this.playbackContext = null;
        this.audioBufferManager = null;  // New buffer manager
        this.nextStartTime = 0;
        this.isStreamingActive = false;
        this.mp3Queue = [];
        this.totalSamplesQueued = 0;
        
        // Audio format for playback
        this.channels = 1; // Mono
        
        // Debug tracking
        this.debugMode = true;
        this.packetSequence = 0;
        this.totalBytesSent = 0;
        this.packetStats = [];
        this.startTime = null;
        this.receivedChunkCount = 0;
        
        // Keyboard state
        this.spacebarPressed = false;
        this.keyboardRecording = false;
        
        // Request tracking
        this.pendingRequests = new Map();
        this.responseTimeouts = new Map();
        this.requestIdCounter = 0;
        
        // Rate limiting
        this.rateLimits = null;
        
        // Session persistence
        this.persistentSessionId = this.loadSessionId();
        
        // Session tracking
        this.sessionNumber = this.loadSessionNumber();
        this.sessionHistory = this.loadSessionHistory();
        
        // Reconnection with exponential backoff
        this.reconnectAttempts = 0;
        this.maxReconnectAttempts = 10;
        this.baseReconnectDelay = 1000;
        this.maxReconnectDelay = 30000;
        
        this.init();
    }

    async init() {
        this.setupEventListeners();
        this.setupAudioVisualization();
        await this.requestMicrophonePermission();
        this.setupAudioPlaybackContext();
    }

    setupAudioPlaybackContext() {
        // Initialize Web Audio API context for playback
        this.playbackContext = new (window.AudioContext || window.webkitAudioContext)({
            sampleRate: this.sampleRate
        });
        
        // Create gain node for volume control
        this.gainNode = this.playbackContext.createGain();
        this.gainNode.gain.value = this.volume;
        this.gainNode.connect(this.playbackContext.destination);
        
        // Initialize the audio buffer manager
        if (typeof AudioBufferManager !== 'undefined') {
            this.audioBufferManager = new AudioBufferManager(this.playbackContext, this.gainNode);
            this.log('Audio buffer manager initialized');
        } else {
            this.log('WARNING: AudioBufferManager not loaded, using fallback');
        }
        
        this.log('Web Audio playback context initialized');
    }

    setupEventListeners() {
        // Recording button
        const recordButton = document.getElementById('recordButton');
        recordButton.addEventListener('mousedown', () => this.startRecording());
        recordButton.addEventListener('mouseup', () => this.stopRecording());
        recordButton.addEventListener('mouseleave', () => this.stopRecording());
        
        // Touch events for mobile
        recordButton.addEventListener('touchstart', (e) => {
            e.preventDefault();
            this.startRecording();
        });
        recordButton.addEventListener('touchend', (e) => {
            e.preventDefault();
            this.stopRecording();
        });

        // Recording mode change
        document.querySelectorAll('input[name="recordingMode"]').forEach(radio => {
            radio.addEventListener('change', (e) => {
                this.recordingMode = e.target.value;
                this.updateRecordingButton();
            });
        });

        // Settings
        document.getElementById('voiceSelect').addEventListener('change', (e) => {
            this.currentVoice = e.target.value;
        });

        document.getElementById('languageSelect').addEventListener('change', (e) => {
            this.currentLanguage = e.target.value;
        });

        document.getElementById('volumeSlider').addEventListener('input', (e) => {
            this.volume = e.target.value / 100;
            document.getElementById('volumeValue').textContent = e.target.value + '%';
            if (this.gainNode) {
                this.gainNode.gain.value = this.volume;
            }
        });

        // Clear conversation
        document.getElementById('clearButton').addEventListener('click', () => {
            this.clearConversation();
        });

        // Connect button
        document.getElementById('connectButton').addEventListener('click', () => {
            this.connectWebSocket();
        });

        // Settings panel
        document.getElementById('settingsButton').addEventListener('click', () => {
            document.getElementById('settingsPanel').classList.add('open');
        });

        document.getElementById('settingsClose').addEventListener('click', () => {
            document.getElementById('settingsPanel').classList.remove('open');
        });

        // Help modal
        document.getElementById('helpButton').addEventListener('click', () => {
            document.getElementById('helpModal').style.display = 'block';
        });

        // Modal close buttons
        document.querySelectorAll('.modal-close').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.target.closest('.modal').style.display = 'none';
            });
        });

        // Click outside modal to close
        window.addEventListener('click', (e) => {
            if (e.target.classList.contains('modal')) {
                e.target.style.display = 'none';
            }
        });

        // Keyboard events for push-to-talk
        document.addEventListener('keydown', (e) => {
            if (e.code === 'Space' && !this.isTypingInInput(e.target)) {
                e.preventDefault();
                
                if (!this.spacebarPressed) {
                    this.spacebarPressed = true;
                    this.keyboardRecording = true;
                    this.startRecording();
                    this.log('Spacebar pressed - starting recording');
                }
            }
        });

        document.addEventListener('keyup', (e) => {
            if (e.code === 'Space' && this.spacebarPressed) {
                e.preventDefault();
                this.spacebarPressed = false;
                this.keyboardRecording = false;
                this.stopRecording();
                this.log('Spacebar released - stopping recording');
            }
        });
        
        // Text input events
        const textInput = document.getElementById('textInput');
        const sendTextButton = document.getElementById('sendTextButton');
        
        if (textInput && sendTextButton) {
            sendTextButton.addEventListener('click', () => {
                const text = textInput.value.trim();
                if (text) {
                    this.sendTextInput(text);
                    textInput.value = '';
                }
            });
            
            textInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') {
                    const text = textInput.value.trim();
                    if (text) {
                        this.sendTextInput(text);
                        textInput.value = '';
                    }
                }
            });
        }
    }

    setupAudioVisualization() {
        this.canvas = document.getElementById('audioCanvas');
        this.canvasCtx = this.canvas.getContext('2d');
        
        const rect = this.canvas.getBoundingClientRect();
        this.canvas.width = rect.width * window.devicePixelRatio;
        this.canvas.height = rect.height * window.devicePixelRatio;
        this.canvasCtx.scale(window.devicePixelRatio, window.devicePixelRatio);
    }

    async requestMicrophonePermission() {
        try {
            const stream = await navigator.mediaDevices.getUserMedia({ 
                audio: {
                    sampleRate: 16000,
                    channelCount: 1,
                    echoCancellation: true,
                    noiseSuppression: true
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
                this.log('Sent stop_recording event');
            };
            
            this.updateStatus('Microphone ready');
            document.getElementById('recordButton').disabled = false;
            
        } catch (error) {
            console.error('Error accessing microphone:', error);
            this.showError('Microphone access denied. Please allow microphone access and refresh the page.');
        }
    }

    connectWebSocket() {
        const jwtToken = this.getJwtToken();
        if (!jwtToken) {
            this.showError('Please enter a JWT token to connect');
            return;
        }

        const socketOptions = {
            reconnection: true,
            reconnectionAttempts: this.maxReconnectAttempts,
            reconnectionDelay: this.baseReconnectDelay,
            reconnectionDelayMax: this.maxReconnectDelay,
            timeout: 10000,
            transports: ['websocket'],
            upgrade: false,
            query: {
                jwt: jwtToken,
                ...(this.persistentSessionId && { sessionId: this.persistentSessionId })
            }
        };

        this.socket = io(socketOptions);
        
        this.socket.on('connect', () => {
            this.isConnected = true;
            this.reconnectAttempts = 0;
            this.updateConnectionStatus(true);
            this.updateStatus('Connected');
            
            console.log('Socket.IO transport:', this.socket.io.engine.transport.name);
            console.log('Socket ID:', this.socket.id);
            
            if (this.persistentSessionId && this.persistentSessionId !== this.sessionId) {
                this.socket.emit('restore_session', { 
                    previousSessionId: this.persistentSessionId
                });
            }
            
            setTimeout(() => {
                this.requestConversationHistory();
            }, 1000);
        });
        
        this.socket.on('disconnect', () => {
            this.isConnected = false;
            this.updateConnectionStatus(false);
            this.updateStatus('Disconnected');
            this.clearPendingRequests();
            this.stopAudioStreaming();
        });
        
        this.socket.on('connected', (data) => {
            const previousSessionId = this.sessionId;
            this.sessionId = data.session_id;
            
            if (this.responseTimeouts.size > 0) {
                this.log(`Clearing ${this.responseTimeouts.size} pending timeouts on reconnection`);
                this.responseTimeouts.forEach(timeout => clearTimeout(timeout));
                this.responseTimeouts.clear();
                this.pendingRequests.clear();
            }
            
            const isNewSession = !previousSessionId || previousSessionId !== this.sessionId;
            
            if (isNewSession) {
                this.sessionNumber++;
                this.saveSessionNumber(this.sessionNumber);
                this.addToSessionHistory(this.sessionId, this.sessionNumber);
                this.log(`New session established: #${this.sessionNumber} (${this.sessionId.substr(0, 8)})`);
                this.showMessage(`Session #${this.sessionNumber} started`, 'info');
            } else {
                this.log(`Reconnected to existing session: #${this.sessionNumber} (${this.sessionId.substr(0, 8)})`);
                this.showMessage(`Reconnected to session #${this.sessionNumber}`, 'success');
            }
            
            this.saveSessionId(this.sessionId);
            document.getElementById('sessionId').textContent = `#${this.sessionNumber}: ${this.sessionId.substr(0, 8)}`;
            this.updateStatus('Ready to listen');
            
            if (data.config && data.config.debug_mode) {
                this.debugMode = true;
                this.log('Debug mode enabled');
            }
            
            if (data.config && data.config.rate_limits) {
                this.rateLimits = data.config.rate_limits;
                this.log(`Rate limits configured: ${JSON.stringify(this.rateLimits)}`);
            }
        });
        
        // MP3 audio streaming handler
        this.socket.on('audio_response', (data) => {
            this.log('Received audio_response event');
            
            if (this.currentRecordingId && this.responseTimeouts.has(this.currentRecordingId)) {
                clearTimeout(this.responseTimeouts.get(this.currentRecordingId));
                this.responseTimeouts.delete(this.currentRecordingId);
                this.pendingRequests.delete(this.currentRecordingId);
            }

            this.handleMP3AudioChunk(data);
        });
        
        this.socket.on('error', (data) => {
            if (data.type === 'rate_limit') {
                this.log(`Rate limit hit - remaining requests: ${data.remaining}`);
                this.showError(`Too many audio submissions. Please slow down. (${data.remaining} requests remaining)`);
                this.updateStatus('Rate limited - please wait');
            } else {
                this.showError(data.error);
            }
        });
        
        this.socket.on('session_restored', (data) => {
            if (data.status === 'restored') {
                this.log(`Session restored successfully - ${data.historyCount} messages in history`);
                this.showMessage('Previous session restored', 'success');
            } else {
                this.log('Session restoration failed - starting fresh');
            }
        });
        
        this.socket.on('reconnect_attempt', (attemptNumber) => {
            this.reconnectAttempts = attemptNumber;
            const delay = Math.min(
                this.baseReconnectDelay * Math.pow(2, attemptNumber - 1),
                this.maxReconnectDelay
            );
            this.log(`Reconnection attempt ${attemptNumber} with delay ${delay}ms`);
            this.updateStatus(`Reconnecting... (attempt ${attemptNumber})`);
        });
        
        this.socket.on('reconnect_failed', () => {
            this.log('All reconnection attempts failed');
            this.updateStatus('Connection failed - please refresh page');
            this.showError('Unable to reconnect to server. Please refresh the page.');
        });
        
        this.socket.on('reconnect', (attemptNumber) => {
            this.log(`Reconnected successfully after ${attemptNumber} attempts`);
            this.showMessage('Connection restored', 'success');
        });
        
        // Conversation management events
        this.socket.on('transcription', (data) => {
            this.displayTranscription(data.text);
        });
        
        this.socket.on('assistant_response', (data) => {
            this.displayAssistantResponse(data.text);
        });
        
        this.socket.on('conversation_history', (data) => {
            this.displayConversationHistory(data.history);
        });
        
        this.socket.on('conversation_cleared', (data) => {
            this.clearConversationLocal();
            this.showMessage('Conversation cleared', 'success');
        });
        
        // Server-initiated disconnect handler
        this.socket.on('server_disconnect', (data) => {
            console.log('Received server_disconnect event');
            console.log(data);
            this.handleServerDisconnect(data);
        });
    }

    // MP3 AUDIO STREAMING HANDLER
    handleMP3AudioChunk(data) {
        // Use buffer manager if available
        if (this.audioBufferManager) {
            // Handle stream start
            if (data.chunk_type === 'stream_start') {
                this.log(`MP3 stream starting - initializing buffered playback`);
                this.audioBufferManager.reset();
                this.isStreamingActive = true;
                this.updateStatus('Buffering...');
                return;
            }
            
            // Handle stream completion
            if (data.chunk_type === 'stream_complete') {
                this.log(`MP3 stream complete`);
                this.audioBufferManager.endStream();
                this.isStreamingActive = false;
                setTimeout(() => {
                    this.updateStatus('Ready to listen');
                }, 1000);
                return;
            }

            // Handle MP3 audio chunks
            if (data.chunk_type === 'mp3_bytes') {
                let mp3Bytes = data.audio;
                
                // Add chunk to buffer manager
                this.audioBufferManager.addChunk(mp3Bytes, data.chunk_index);
                
                // Update status based on buffer health
                const health = this.audioBufferManager.getBufferHealth();
                if (health.isHealthy && this.isStreamingActive) {
                    this.updateStatus('Speaking...');
                }
                return;
            }
        } else {
            // Fallback to original implementation
            // Handle stream start
            if (data.chunk_type === 'stream_start') {
                this.log(`MP3 stream starting - initializing audio playback`);
                this.initMP3Streaming();
                return;
            }
            
            // Handle stream completion
            if (data.chunk_type === 'stream_complete') {
                this.log(`MP3 stream complete`);
                this.finalizeMP3Streaming();
                return;
            }

            // Handle MP3 audio chunks
            if (data.chunk_type === 'mp3_bytes') {
                let mp3Bytes = data.audio;

                // Stream MP3 data immediately
                this.streamMP3Chunk(mp3Bytes);
                return;
            }
        }

        // Handle unexpected chunk types
        this.log(`WARNING: Received unexpected chunk type: ${data.chunk_type}`);
        this.showError(`Unexpected audio chunk type: ${data.chunk_type}`);
        this.updateStatus('Error processing audio stream');
        this.finalizeMP3Streaming();
    }

    initMP3Streaming() {
        this.log('Initializing MP3 streaming playback');
        
        // Resume audio context if suspended
        if (this.playbackContext.state === 'suspended') {
            this.playbackContext.resume();
        }
        
        // Reset streaming state
        this.isStreamingActive = true;
        this.receivedChunkCount = 0;
        this.nextStartTime = this.playbackContext.currentTime;
        this.mp3Queue = [];
        this.totalSamplesQueued = 0;
        
        this.updateStatus('Speaking...');
    }

    streamMP3Chunk(mp3Bytes) {
        if (!this.isStreamingActive) {
            this.log('WARNING: Received MP3 chunk without active stream');
            this.initMP3Streaming();
        }
        
        this.receivedChunkCount++;

        this.log(`Received MP3 chunk #${this.receivedChunkCount} - size: ${mp3Bytes.byteLength} bytes`);
        console.log(mp3Bytes);
        
        // Decode MP3 bytes using Web Audio API
        this.playbackContext.decodeAudioData(
            mp3Bytes.slice(), // Create a copy of the array buffer
            (audioBuffer) => {
                // Successfully decoded MP3 to audio buffer
                this.scheduleAudioBuffer(audioBuffer);
            },
            (error) => {
                this.log(`Error decoding MP3 chunk: ${error}`);
                this.showError('Failed to decode audio chunk');
            }
        );
    }

    scheduleAudioBuffer(audioBuffer) {
        // Create buffer source
        const source = this.playbackContext.createBufferSource();
        source.buffer = audioBuffer;
        source.connect(this.gainNode);
        
        // Schedule playback at the next available time
        const startTime = Math.max(this.nextStartTime, this.playbackContext.currentTime);
        source.start(startTime);
        
        // Update next start time
        this.nextStartTime = startTime + audioBuffer.duration;
        
        // Track total samples for debugging
        this.totalSamplesQueued += audioBuffer.length;
        
        // Clean up when done
        source.onended = () => {
            source.disconnect();
        };
    }

    finalizeMP3Streaming() {
        this.isStreamingActive = false;
        
        // Calculate total duration
        this.log(`MP3 streaming complete - ${this.receivedChunkCount} chunks, total samples queued: ${this.totalSamplesQueued}`);
        
        // Update status after audio finishes playing
        const remainingTime = Math.max(0, this.nextStartTime - this.playbackContext.currentTime);
        setTimeout(() => {
            this.updateStatus('Ready to listen');
        }, remainingTime * 1000);
    }

    stopAudioStreaming() {
        this.log('Stopping audio streaming');
        this.isStreamingActive = false;
        
        // Stop buffer manager if available
        if (this.audioBufferManager) {
            this.audioBufferManager.reset();
        }
        
        // Stop all scheduled audio
        if (this.playbackContext) {
            this.playbackContext.suspend();
        }
        
        // Reset state
        this.mp3Queue = [];
        this.totalSamplesQueued = 0;
    }
    
    handleServerDisconnect(data) {
        this.log(`Server initiating disconnect - Reason: ${data.reason}, Message: ${data.message}`);
        
        // Update UI immediately
        this.updateConnectionStatus(false);
        this.updateStatus('Server disconnecting...');
        
        // Stop any ongoing recording or audio playback
        if (this.isRecording) {
            this.stopRecording();
        }
        this.stopAudioStreaming();
        
        // Clear pending requests
        this.clearPendingRequests();
        
        // Show user-friendly message based on reason
        let userMessage = data.message;
        let messageType = 'info';
        
        switch (data.reason) {
            case 'server_shutdown':
                userMessage = 'Server is shutting down. Please reconnect in a few moments.';
                messageType = 'warning';
                break;
            case 'maintenance':
                userMessage = 'Server maintenance in progress. Connection will be restored shortly.';
                messageType = 'info';
                break;
            case 'timeout':
                userMessage = 'Session timed out. Please reconnect to continue.';
                messageType = 'warning';
                break;
            case 'rate_limit_exceeded':
                userMessage = 'Too many requests. Please wait before reconnecting.';
                messageType = 'warning';
                break;
            case 'authentication_expired':
                userMessage = 'Authentication expired. Please refresh the page to reconnect.';
                messageType = 'error';
                break;
            default:
                // Use server-provided message
                break;
        }
        
        // Display session statistics if available
        if (data.session_stats) {
            const stats = data.session_stats;
            const duration = Math.round(stats.session_duration);
            this.log(`Session stats - Duration: ${duration}s, Packets: ${stats.packet_count}, Bytes: ${stats.total_bytes}`);
            
            // Add stats to the message for user
            if (duration > 0) {
                userMessage += ` (Session duration: ${Math.floor(duration/60)}m ${duration%60}s)`;
            }
        }
        
        // Show the message to user
        this.showMessage(userMessage, messageType);
        
        // For authentication errors, suggest page refresh
        if (data.reason === 'authentication_expired') {
            setTimeout(() => {
                if (confirm('Authentication expired. Would you like to refresh the page?')) {
                    window.location.reload();
                }
            }, 2000);
        }
        
        // Disable reconnection for certain reasons
        if (['authentication_expired', 'rate_limit_exceeded'].includes(data.reason)) {
            this.socket.disconnect();
            // Prevent automatic reconnection
            this.socket.io.reconnection(false);
        }
    }

    startRecording() {
        if (!this.isConnected || !this.mediaRecorder || this.isRecording) {
            return;
        }

        if (this.recordingMode === 'voice-activation' && this.isVoiceActivationActive) {
            this.stopRecording();
            return;
        }
        
        if (this.responseTimeouts.size > 0) {
            this.log(`Clearing ${this.responseTimeouts.size} pending response timeouts before new recording`);
            this.responseTimeouts.forEach(timeout => clearTimeout(timeout));
            this.responseTimeouts.clear();
            this.pendingRequests.clear();
        }

        // Stop any ongoing audio playback
        this.stopAudioStreaming();

        this.isRecording = true;
        this.audioChunks = [];
        
        this.packetSequence = 0;
        this.totalBytesSent = 0;
        this.packetStats = [];
        this.startTime = Date.now();
        
        this.currentRecordingId = `rec_${Date.now()}`;
        
        this.log(`Starting recording... ID: ${this.currentRecordingId}`);
        
        this.mediaRecorder.start(100);
        this.updateStatus('Recording...');
        this.updateRecordingButton();
        this.startAudioVisualization();
        
        if (this.recordingMode === 'voice-activation') {
            this.isVoiceActivationActive = true;
            setTimeout(() => {
                if (this.isVoiceActivationActive) {
                    this.stopRecording();
                }
            }, 10000);
        }
    }

    stopRecording() {
        if (!this.isRecording) {
            return;
        }

        this.isRecording = false;
        this.isVoiceActivationActive = false;
        
        const duration = (Date.now() - this.startTime) / 1000;
        this.log(`Stopping recording after ${duration.toFixed(2)}s`);
        
        this.mediaRecorder.stop();
        this.updateStatus('Processing...');
        this.updateRecordingButton();
        this.stopAudioVisualization();
        
        this.log(`Recording stats - packets: ${this.packetSequence}, bytes: ${this.totalBytesSent}, duration: ${duration.toFixed(2)}s`);
        
        const recordingId = this.currentRecordingId;
        const responseTimeout = setTimeout(() => {
            if (this.pendingRequests.has(recordingId)) {
                this.log(`WARNING: No response for recording ${recordingId} after 60 seconds`);
                this.showError('Server response timeout. Please try again.');
                this.updateStatus('Ready to listen');
                this.pendingRequests.delete(recordingId);
            }
        }, 60000);
        
        this.responseTimeouts.set(recordingId, responseTimeout);
        this.pendingRequests.set(recordingId, {
            type: 'recording',
            timestamp: Date.now(),
            packetCount: this.packetSequence
        });
    }

    sendAudioChunk(blob) {
        if (!this.isConnected) {
            this.log('WARNING: Attempting to send audio while disconnected');
            return;
        }
        
        const requestId = `audio_${this.requestIdCounter++}_${Date.now()}`;
        const packet = {
            audio: blob,
            format: 'webm',
            language: this.currentLanguage,
            sequence: this.packetSequence++,
            timestamp: Date.now(),
            size: blob.size,
            requestId: requestId
        };
        
        this.totalBytesSent += blob.size;
        this.packetStats.push({
            sequence: packet.sequence,
            size: blob.size,
            timestamp: packet.timestamp
        });
        
        this.pendingRequests.set(requestId, {
            type: 'audio_chunk',
            timestamp: Date.now(),
            sequence: packet.sequence
        });
        
        this.log(`Streaming binary packet ${packet.sequence} - ${blob.size} bytes - ID: ${requestId}`);
        
        this.socket.emit('audio_stream', packet, (ack) => {
            console.log(`Audio packet ${packet.sequence} acknowledged:`, ack);
            if (this.pendingRequests.has(requestId)) {
                const latency = Date.now() - this.pendingRequests.get(requestId).timestamp;
                this.log(`Packet ${packet.sequence} ACK latency: ${latency}ms`);
                this.pendingRequests.delete(requestId);
            }
        });
    }

    startAudioVisualization() {
        if (!this.analyser) return;
        
        const draw = () => {
            if (!this.isRecording) return;
            
            const bufferLength = this.analyser.frequencyBinCount;
            const dataArray = new Uint8Array(bufferLength);
            this.analyser.getByteFrequencyData(dataArray);
            
            this.canvasCtx.fillStyle = 'rgb(20, 20, 20)';
            this.canvasCtx.fillRect(0, 0, this.canvas.width / window.devicePixelRatio, this.canvas.height / window.devicePixelRatio);
            
            const barWidth = (this.canvas.width / window.devicePixelRatio) / bufferLength * 2.5;
            let x = 0;
            
            for (let i = 0; i < bufferLength; i++) {
                const barHeight = (dataArray[i] / 255.0) * (this.canvas.height / window.devicePixelRatio);
                
                const red = barHeight + 25 * (i / bufferLength);
                const green = 250 * (i / bufferLength);
                const blue = 50;
                
                this.canvasCtx.fillStyle = `rgb(${red},${green},${blue})`;
                this.canvasCtx.fillRect(x, (this.canvas.height / window.devicePixelRatio) - barHeight, barWidth, barHeight);
                
                x += barWidth + 1;
            }
            
            const average = dataArray.reduce((a, b) => a + b) / dataArray.length;
            const volumePercent = (average / 255) * 100;
            document.getElementById('volumeBar').style.width = volumePercent + '%';
            
            this.animationId = requestAnimationFrame(draw);
        };
        
        draw();
    }

    stopAudioVisualization() {
        if (this.animationId) {
            cancelAnimationFrame(this.animationId);
            this.animationId = null;
        }
        
        this.canvasCtx.fillStyle = 'rgb(20, 20, 20)';
        this.canvasCtx.fillRect(0, 0, this.canvas.width / window.devicePixelRatio, this.canvas.height / window.devicePixelRatio);
        
        document.getElementById('volumeBar').style.width = '0%';
    }
    
    clearPendingRequests() {
        this.responseTimeouts.forEach(timeout => clearTimeout(timeout));
        this.responseTimeouts.clear();
        
        const pendingCount = this.pendingRequests.size;
        if (pendingCount > 0) {
            this.log(`Clearing ${pendingCount} pending requests due to disconnection`);
            this.pendingRequests.clear();
        }
    }

    clearConversation() {
        if (this.isConnected) {
            this.socket.emit('clear_conversation');
            this.log('Sent clear_conversation request to server');
        } else {
            this.clearConversationLocal();
        }
    }

    clearConversationLocal() {
        document.getElementById('conversationHistory').innerHTML = '';
        this.log('Conversation cleared locally');
    }
    
    requestConversationHistory() {
        if (this.isConnected) {
            this.socket.emit('get_conversation_history');
            this.log('Requested conversation history from server');
        }
    }
    
    displayTranscription(text) {
        console.log('[TRANSCRIPTION] Displaying transcription:', text);
        this.addToConversationDisplay('user', text);
        this.log(`Displayed transcription: ${text}`);
        this.currentResponseAdded = false;
        this.updateStatus('Processing...');
    }
    
    displayAssistantResponse(text, isStreaming = false) {
        if (!this.currentResponseAdded) {
            this.addToConversationDisplay('assistant', text);
            this.currentResponseAdded = true;
            this.log(`Displayed assistant response: ${text.substring(0, 50)}...`);
        }
        
        if (!isStreaming) {
            this.updateStatus('Ready to listen');
        }
    }
    
    displayConversationHistory(history) {
        const historyEl = document.getElementById('conversationHistory');
        if (!historyEl) return;
        
        historyEl.innerHTML = '';
        
        if (!history || history.length === 0) {
            historyEl.innerHTML = '<div class="conversation-empty">No conversation history</div>';
            return;
        }
        
        history.forEach((turn, index) => {
            this.addConversationTurn(turn.user, turn.assistant, turn.timestamp, false);
        });
        
        this.log(`Displayed conversation history: ${history.length} turns`);
        historyEl.scrollTop = historyEl.scrollHeight;
    }
    
    addToConversationDisplay(role, text) {
        console.log('[ADD_TO_CONV] Adding message:', { role, text: text.substring(0, 50) });
        const historyEl = document.getElementById('conversationHistory');
        if (!historyEl) {
            console.error('[ADD_TO_CONV] conversationHistory element not found!');
            return;
        }
        
        const emptyMsg = historyEl.querySelector('.conversation-empty');
        if (emptyMsg) {
            emptyMsg.remove();
        }
        
        const messageEl = document.createElement('div');
        messageEl.className = `conversation-message ${role}-message`;
        messageEl.innerHTML = `
            <div class="message-role">${role === 'user' ? 'You' : 'Assistant'}:</div>
            <div class="message-text">${this.escapeHtml(text)}</div>
            <div class="message-timestamp">${new Date().toLocaleTimeString()}</div>
        `;
        
        historyEl.appendChild(messageEl);
        console.log('[ADD_TO_CONV] Message added to DOM');
        historyEl.scrollTop = historyEl.scrollHeight;
    }
    
    addConversationTurn(userText, assistantText, timestamp, scrollToBottom = true) {
        const historyEl = document.getElementById('conversationHistory');
        if (!historyEl) return;
        
        const emptyMsg = historyEl.querySelector('.conversation-empty');
        if (emptyMsg) {
            emptyMsg.remove();
        }
        
        const turnEl = document.createElement('div');
        turnEl.className = 'conversation-turn';
        
        const time = timestamp ? new Date(timestamp).toLocaleTimeString() : new Date().toLocaleTimeString();
        
        turnEl.innerHTML = `
            <div class="conversation-message user-message">
                <div class="message-role">You:</div>
                <div class="message-text">${this.escapeHtml(userText)}</div>
            </div>
            <div class="conversation-message assistant-message">
                <div class="message-role">Assistant:</div>
                <div class="message-text">${this.escapeHtml(assistantText)}</div>
            </div>
            <div class="conversation-timestamp">${time}</div>
        `;
        
        historyEl.appendChild(turnEl);
        
        if (scrollToBottom) {
            historyEl.scrollTop = historyEl.scrollHeight;
        }
    }
    
    sendTextInput(text) {
        if (!this.isConnected) {
            this.showError('Not connected to server');
            return;
        }
        
        if (!text || !text.trim()) {
            this.showError('Please enter some text');
            return;
        }
        
        // Stop any ongoing audio playback
        this.stopAudioStreaming();
        
        this.socket.emit('text_input', { text: text.trim() });
        this.log(`Sent text input: ${text}`);
        
        this.addToConversationDisplay('user', text.trim());
        this.currentResponseAdded = false;
        this.updateStatus('Processing text...');
    }
    
    escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    updateConnectionStatus(connected) {
        const indicator = document.getElementById('statusIndicator');
        const text = document.getElementById('statusText');
        
        if (connected) {
            indicator.className = 'status-indicator connected';
            text.textContent = 'Connected';
        } else {
            indicator.className = 'status-indicator disconnected';
            text.textContent = 'Disconnected';
        }
    }

    updateStatus(message) {
        document.getElementById('statusMessage').textContent = message;
        document.getElementById('systemStatus').textContent = message;
    }

    updateRecordingButton() {
        const button = document.getElementById('recordButton');
        const icon = button.querySelector('i');
        const text = button.querySelector('.button-text');
        
        if (this.isRecording) {
            button.classList.add('recording');
            icon.className = 'fas fa-stop';
            
            if (this.keyboardRecording) {
                text.textContent = 'Recording (Spacebar)...';
            } else {
                text.textContent = 'Recording...';
            }
        } else {
            button.classList.remove('recording');
            icon.className = 'fas fa-microphone';
            
            if (this.recordingMode === 'push-to-talk') {
                text.textContent = 'Hold to Talk or Press Spacebar';
            } else {
                text.textContent = this.isVoiceActivationActive ? 'Stop Listening' : 'Click to Talk';
            }
        }
    }

    showError(message) {
        this.log(`Error: ${message}`);
        document.getElementById('errorMessage').textContent = message;
        document.getElementById('errorModal').style.display = 'block';
    }
    
    showMessage(message, type = 'info') {
        this.log(`${type.toUpperCase()}: ${message}`);
        const statusEl = document.getElementById('statusMessage');
        if (statusEl) {
            const originalText = statusEl.textContent;
            statusEl.textContent = message;
            statusEl.style.color = type === 'success' ? '#28a745' : '#17a2b8';
            setTimeout(() => {
                statusEl.textContent = originalText;
                statusEl.style.color = '';
            }, 3000);
        }
    }
    
    log(message) {
        // if (this.debugMode) {
            const timestamp = new Date().toISOString();
            console.log(`[${timestamp}] [${this.sessionId ? this.sessionId.substr(0, 8) : 'NO_SESSION'}] ${message}`);
        // }
    }
    
    isTypingInInput(element) {
        const inputTypes = ['input', 'textarea', 'select'];
        return inputTypes.includes(element.tagName.toLowerCase()) || 
               element.contentEditable === 'true';
    }
    
    getJwtToken() {
        const jwtInput = document.getElementById('jwtToken');
        if (jwtInput) {
            return jwtInput.value.trim();
        }
        return null;
    }
    
    saveSessionId(sessionId) {
        try {
            localStorage.setItem('voiceClientSessionId', sessionId);
            localStorage.setItem('voiceClientSessionTime', Date.now().toString());
        } catch (e) {
            this.log('Failed to save session ID to localStorage');
        }
    }
    
    loadSessionId() {
        try {
            const sessionId = localStorage.getItem('voiceClientSessionId');
            const sessionTime = localStorage.getItem('voiceClientSessionTime');
            
            if (sessionId && sessionTime) {
                const age = Date.now() - parseInt(sessionTime);
                if (age < 3600000) {
                    this.log(`Found previous session: ${sessionId.substr(0, 8)} (${Math.floor(age / 1000)}s old)`);
                    return sessionId;
                }
            }
        } catch (e) {
            this.log('Failed to load session ID from localStorage');
        }
        return null;
    }
    
    saveSessionNumber(sessionNumber) {
        try {
            localStorage.setItem('voiceClientSessionNumber', sessionNumber.toString());
        } catch (e) {
            this.log('Failed to save session number to localStorage');
        }
    }
    
    loadSessionNumber() {
        try {
            const sessionNumber = localStorage.getItem('voiceClientSessionNumber');
            if (sessionNumber) {
                return parseInt(sessionNumber);
            }
        } catch (e) {
            this.log('Failed to load session number from localStorage');
        }
        return 0;
    }
    
    saveSessionHistory(history) {
        try {
            localStorage.setItem('voiceClientSessionHistory', JSON.stringify(history));
        } catch (e) {
            this.log('Failed to save session history to localStorage');
        }
    }
    
    loadSessionHistory() {
        try {
            const history = localStorage.getItem('voiceClientSessionHistory');
            if (history) {
                return JSON.parse(history);
            }
        } catch (e) {
            this.log('Failed to load session history from localStorage');
        }
        return [];
    }
    
    addToSessionHistory(sessionId, sessionNumber) {
        this.sessionHistory.push({
            sessionId: sessionId,
            sessionNumber: sessionNumber,
            timestamp: Date.now(),
            connected: new Date().toISOString()
        });
        
        if (this.sessionHistory.length > 20) {
            this.sessionHistory = this.sessionHistory.slice(-20);
        }
        
        this.saveSessionHistory(this.sessionHistory);
        this.log(`Added to session history: #${sessionNumber} (${sessionId.substr(0, 8)})`);
    }
}

// Global functions for modal controls
function closeErrorModal() {
    document.getElementById('errorModal').style.display = 'none';
}

function closeHelpModal() {
    document.getElementById('helpModal').style.display = 'none';
}

// Initialize voice client when page loads
document.addEventListener('DOMContentLoaded', () => {
    window.voiceClient = new VoiceClient();
    
    console.log('Voice client initialized with MP3 streaming');
    console.log('Using Web Audio API for low-latency playback');
    console.log('MP3 format: 24kHz, mono');
});