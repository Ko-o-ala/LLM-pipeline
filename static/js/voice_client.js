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
        
        // Audio queue for playback
        this.audioQueue = [];
        this.isPlayingAudio = false;
        this.audioUrls = new Set(); // Track all audio URLs for cleanup
        this.audioQueueLock = false; // Simple mutex for queue operations
        this.maxAudioUrls = 50; // Limit audio URLs to prevent memory leaks
        
        // Continuous audio stream reconstruction
        this.currentAudioStream = null; // Current MP3 stream being reconstructed
        this.audioStreamChunks = []; // Accumulate MP3 byte chunks
        this.isReceivingStream = false; // Track if currently receiving stream
        
        // Debug tracking
        this.debugMode = true; // Enable debug mode for troubleshooting
        this.packetSequence = 0;
        this.totalBytesSent = 0;
        this.packetStats = [];
        this.startTime = null;
        
        // Keyboard state
        this.spacebarPressed = false;
        this.keyboardRecording = false;
        
        // Request tracking
        this.pendingRequests = new Map();
        this.responseTimeouts = new Map();
        this.requestIdCounter = 0;
        
        // Rate limiting
        this.rateLimits = null;
        
        // Heartbeat
        this.heartbeatInterval = null;
        this.lastPongTime = Date.now();
        
        // Session persistence
        this.persistentSessionId = this.loadSessionId();
        
        // Session tracking
        this.sessionNumber = this.loadSessionNumber();
        this.sessionHistory = this.loadSessionHistory();
        
        // Reconnection with exponential backoff
        this.reconnectAttempts = 0;
        this.maxReconnectAttempts = 10;
        this.baseReconnectDelay = 1000; // 1 second
        this.maxReconnectDelay = 30000; // 30 seconds
        
        this.init();
    }

    async init() {
        this.setupEventListeners();
        this.setupAudioVisualization();
        await this.requestMicrophonePermission();
        this.connectWebSocket();
        
        // Enable audio playback on first user interaction
        this.setupAudioPlaybackUnlock();
        
        // Start diagnostic monitoring
        this.startDiagnostics();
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
        });

        // Clear conversation
        document.getElementById('clearButton').addEventListener('click', () => {
            this.clearConversation();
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
            // Only handle spacebar and only if not typing in an input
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
    }

    setupAudioVisualization() {
        this.canvas = document.getElementById('audioCanvas');
        this.canvasCtx = this.canvas.getContext('2d');
        
        // Set canvas size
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
            
            // Setup audio context for visualization
            this.audioContext = new (window.AudioContext || window.webkitAudioContext)();
            this.analyser = this.audioContext.createAnalyser();
            this.microphone = this.audioContext.createMediaStreamSource(stream);
            this.microphone.connect(this.analyser);
            
            this.analyser.fftSize = 256;
            this.analyser.smoothingTimeConstant = 0.8;
            
            // Setup media recorder
            this.mediaRecorder = new MediaRecorder(stream, {
                mimeType: 'audio/webm;codecs=opus'
            });
            
            this.mediaRecorder.ondataavailable = (event) => {
                if (event.data.size > 0) {
                    // Stream the chunk immediately instead of buffering
                    this.sendAudioChunk(event.data);
                }
            };
            
            this.mediaRecorder.onstop = () => {
                // Send stop signal to server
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
        // Include session ID in connection if we have one
        const socketOptions = {
            reconnection: true,
            reconnectionAttempts: this.maxReconnectAttempts,
            reconnectionDelay: this.baseReconnectDelay,
            reconnectionDelayMax: this.maxReconnectDelay,
            timeout: 10000,
            transports: ['websocket'], // Force WebSocket only to avoid polling
            upgrade: false // Don't upgrade from polling
        };
        
        if (this.persistentSessionId) {
            socketOptions.query = { sessionId: this.persistentSessionId };
            this.log(`Attempting to reconnect with session: ${this.persistentSessionId}`);
        }
        
        this.socket = io(socketOptions);
        
        // Add catch-all event listener FIRST before any other listeners
        this.socket.onAny((eventName, ...args) => {
            console.log(`[CATCH-ALL] Received event: ${eventName}`, args);
            this.log(`CATCH-ALL EVENT: ${eventName} with ${args.length} args`);
        });
        
        // Monitor the underlying engine for older Socket.IO versions
        if (this.socket.onevent) {
            const originalOnevent = this.socket.onevent;
            this.socket.onevent = function(packet) {
                console.log('[ONEVENT] Incoming packet:', packet);
                originalOnevent.call(this, packet);
            };
        }
        
        this.socket.on('connect', () => {
            this.isConnected = true;
            this.reconnectAttempts = 0; // Reset on successful connection
            this.updateConnectionStatus(true);
            this.updateStatus('Connected');
            
            // Log transport information
            console.log('Socket.IO transport:', this.socket.io.engine.transport.name);
            console.log('Socket ID:', this.socket.id);
            console.log('Socket connected:', this.socket.connected);
            
            // Monitor transport upgrades
            this.socket.io.on('upgrade', (transport) => {
                console.log('Transport upgraded to:', transport.name);
            });
            
            // Monitor the underlying engine packets
            if (this.socket.io.engine) {
                this.socket.io.engine.on('packet', (packet) => {
                    console.log('[ENGINE] Packet received:', packet.type, packet.data?.slice ? packet.data.slice(0, 50) : packet.data);
                });
                
                this.socket.io.engine.on('packetCreate', (packet) => {
                    console.log('[ENGINE] Packet sent:', packet.type);
                });
                
                // Monitor WebSocket directly if using websocket transport
                if (this.socket.io.engine.transport && this.socket.io.engine.transport.ws) {
                    const ws = this.socket.io.engine.transport.ws;
                    console.log('WebSocket readyState:', ws.readyState);
                    console.log('WebSocket bufferedAmount:', ws.bufferedAmount);
                    
                    ws.addEventListener('message', (event) => {
                        console.log('[RAW WS] Message received:', event.data.slice(0, 100));
                    });
                    
                    ws.addEventListener('close', (event) => {
                        console.log('[RAW WS] Connection closed:', event.code, event.reason);
                    });
                    
                    ws.addEventListener('error', (event) => {
                        console.log('[RAW WS] Error:', event);
                    });
                }
            }
            
            // If we had a previous session, request to restore it
            if (this.persistentSessionId && this.persistentSessionId !== this.sessionId) {
                this.socket.emit('restore_session', { 
                    previousSessionId: this.persistentSessionId 
                });
            }
        });
        
        this.socket.on('disconnect', () => {
            this.isConnected = false;
            this.updateConnectionStatus(false);
            this.updateStatus('Disconnected');
            this.stopHeartbeat();
            
            // Clean up any pending requests
            this.clearPendingRequests();
            
            // Clean up audio resources
            this.cleanupAudioResources();
        });
        
        this.socket.on('connected', (data) => {
            const previousSessionId = this.sessionId;
            this.sessionId = data.session_id;
            
            // Check if this is a new session
            const isNewSession = !previousSessionId || previousSessionId !== this.sessionId;
            
            if (isNewSession) {
                // Increment session number for new sessions
                this.sessionNumber++;
                this.saveSessionNumber(this.sessionNumber);
                
                // Add to session history
                this.addToSessionHistory(this.sessionId, this.sessionNumber);
                
                this.log(`New session established: #${this.sessionNumber} (${this.sessionId.substr(0, 8)})`);
                this.showMessage(`Session #${this.sessionNumber} started`, 'info');
            } else {
                this.log(`Reconnected to existing session: #${this.sessionNumber} (${this.sessionId.substr(0, 8)})`);
                this.showMessage(`Reconnected to session #${this.sessionNumber}`, 'success');
            }
            
            // Save session ID for reconnection
            this.saveSessionId(this.sessionId);
            
            // Update UI with session info
            document.getElementById('sessionId').textContent = `#${this.sessionNumber}: ${this.sessionId.substr(0, 8)}`;
            this.updateStatus('Ready to listen');
            
            // Enable debug mode if server supports it
            if (data.config && data.config.debug_mode) {
                this.debugMode = true;
                this.log('Debug mode enabled');
            }
            
            // Store rate limits if provided
            if (data.config && data.config.rate_limits) {
                this.rateLimits = data.config.rate_limits;
                this.log(`Rate limits configured: ${JSON.stringify(this.rateLimits)}`);
            }
            
            // Log all registered event listeners
            this.log('Registered socket events:');
            const events = ['audio_response', 'transcription', 'assistant_response', 'processing_error', 'error', 'audio_received'];
            events.forEach(event => {
                const hasListener = this.socket.hasListeners(event);
                this.log(`  - ${event}: ${hasListener ? 'registered' : 'NOT registered'}`);
            });
        });
        
        this.socket.on('audio_received', (data) => {
            // Log all server input comprehensively
            this.logServerInput('audio_received', data);
            
            if (this.debugMode) {
                this.log(`Audio received ack - seq: ${data.sequence}, buffer: ${data.buffer_chunks} chunks, ${data.buffer_duration}s`);
            }
            
            // Clear pending request if we have a requestId
            if (data.requestId && this.pendingRequests.has(data.requestId)) {
                const request = this.pendingRequests.get(data.requestId);
                const latency = Date.now() - request.timestamp;
                this.log(`Request ${data.requestId} acknowledged - latency: ${latency}ms`);
                this.pendingRequests.delete(data.requestId);
            }
            
            this.updateStatus('Processing...');
        });
        
        this.socket.on('transcription', (data) => {
            // Log all server input comprehensively
            this.logServerInput('transcription', data);
            
            this.displayTranscription(data.text);
            
            // Clear recording timeout if we get a transcription
            if (this.currentRecordingId && this.responseTimeouts.has(this.currentRecordingId)) {
                clearTimeout(this.responseTimeouts.get(this.currentRecordingId));
                this.responseTimeouts.delete(this.currentRecordingId);
                this.pendingRequests.delete(this.currentRecordingId);
            }
        });
        
        this.socket.on('assistant_response', (data) => {
            // Log all server input comprehensively
            this.logServerInput('assistant_response', data);
            
            this.displayAssistantResponse(data.text);
        });
        
        this.socket.on('audio_response', (data) => {
            // Log all server input comprehensively
            this.logServerInput('audio_response', data);
            
            this.log('Received audio_response event');
            
            // Handle different chunk types
            if (data.is_chunk && data.chunk_type) {
                this.handleAudioChunk(data);
            } else {
                // Legacy handling for complete audio responses
                if (typeof data.audio === 'string') {
                    this.log(`Audio response data - format: ${data.format}, base64 length: ${data.audio.length}`);
                } else {
                    this.log(`Audio response data - format: ${data.format}, binary size: ${data.audio ? data.audio.byteLength || data.audio.length : 'null'} bytes`);
                }
                
                if (!data.audio) {
                    this.log('ERROR: No audio data in response');
                    this.showError('No audio data received from server');
                    return;
                }
                
                this.playAudioResponse(data.audio, data.format);
            }
        });
        
        this.socket.on('processing_error', (data) => {
            // Log all server input comprehensively
            this.logServerInput('processing_error', data);
            
            // Handle enhanced error information
            const errorDetails = data.error_details || {};
            const errorType = errorDetails.type || 'unknown';
            const errorStage = errorDetails.stage || 'unknown';
            const errorService = errorDetails.service || null;
            
            // Log detailed error information
            this.log(`Processing error - Type: ${errorType}, Stage: ${errorStage}, Service: ${errorService}`);
            
            // Show user-friendly error message
            this.showError(data.error);
            
            // Update status based on error type
            let statusMessage = 'Error occurred';
            if (errorType === 'transcription_error') {
                statusMessage = 'Failed to understand audio';
            } else if (errorType === 'llm_error') {
                statusMessage = 'Failed to generate response';
            } else if (errorType === 'tts_error') {
                statusMessage = 'Failed to generate audio';
            }
            
            this.updateStatus(statusMessage);
            
            // Reset UI state to allow new input
            this.isRecording = false;
            this.isPlayingAudio = false;
            this.updateRecordingButton();
            
            // Clear any pending audio
            this.audioQueue = [];
            
            // Clear response timeouts for current recording
            if (this.currentRecordingId && this.responseTimeouts.has(this.currentRecordingId)) {
                clearTimeout(this.responseTimeouts.get(this.currentRecordingId));
                this.responseTimeouts.delete(this.currentRecordingId);
                this.pendingRequests.delete(this.currentRecordingId);
            }
        });
        
        this.socket.on('error', (data) => {
            // Log all server input comprehensively
            this.logServerInput('error', data);
            
            // Handle rate limit errors specially
            if (data.type === 'rate_limit') {
                this.log(`Rate limit hit - remaining requests: ${data.remaining}`);
                this.showError(`Too many audio submissions. Please slow down. (${data.remaining} requests remaining)`);
                this.updateStatus('Rate limited - please wait');
            } else {
                this.showError(data.error);
            }
        });
        
        // Add missing event handlers
        this.socket.on('recording_stopped', (data) => {
            // Log all server input comprehensively
            this.logServerInput('recording_stopped', data);
            
            this.log(`Recording stop acknowledged - status: ${data.status}`);
            if (data.stats) {
                this.log(`Server stats - packets: ${data.stats.total_packets}, bytes: ${data.stats.total_bytes}, duration: ${data.stats.final_duration}s`);
            }
            this.updateStatus('Ready to listen');
        });
        
        this.socket.on('pong', (data) => {
            // Log all server input comprehensively
            this.logServerInput('pong', data);
            
            this.lastPongTime = Date.now();
            this.log('Heartbeat pong received');
        });
        
        this.socket.on('conversation_cleared', (data) => {
            // Log all server input comprehensively
            this.logServerInput('conversation_cleared', data);
            
            this.log('Conversation cleared acknowledged');
        });
        
        this.socket.on('session_restored', (data) => {
            // Log all server input comprehensively
            this.logServerInput('session_restored', data);
            
            if (data.status === 'restored') {
                this.log(`Session restored successfully - ${data.historyCount} messages in history`);
                this.showMessage('Previous session restored', 'success');
            } else {
                this.log('Session restoration failed - starting fresh');
            }
        });
        
        // Add state change handler (new from our server changes)
        this.socket.on('state_change', (data) => {
            // Log all server input comprehensively
            this.logServerInput('state_change', data);
            
            this.log(`State change: ${data.state} - ${data.message} (ready_for_input: ${data.ready_for_input})`);
            
            // Update status message
            this.updateStatus(data.message);
            
            // Handle ready_for_input flag
            const readyForInput = data.ready_for_input !== false; // Default to true if not specified
            
            // Update UI based on state
            switch(data.state) {
                case 'pending':
                    // Ready for new input
                    this.setInputEnabled(true);
                    this.updateProcessingIndicator(false);
                    break;
                    
                case 'processing_stt':
                    // Processing speech to text
                    this.setInputEnabled(false);
                    this.updateProcessingIndicator(true, 'transcribing');
                    break;
                    
                case 'processing_llm':
                    // Processing with language model
                    this.setInputEnabled(false);
                    this.updateProcessingIndicator(true, 'thinking');
                    break;
                    
                case 'processing_tts':
                    // Converting text to speech
                    this.setInputEnabled(false);
                    this.updateProcessingIndicator(true, 'speaking');
                    break;
                    
                case 'error':
                    // Error state - allow new input
                    this.setInputEnabled(true);
                    this.updateProcessingIndicator(false);
                    break;
                    
                default:
                    this.log(`Unknown state: ${data.state}`);
            }
            
            // Override with explicit ready_for_input if provided
            if (data.hasOwnProperty('ready_for_input')) {
                this.setInputEnabled(data.ready_for_input);
            }
        });
        
        // Start heartbeat
        this.startHeartbeat();
        
        // Socket.IO reconnection events for exponential backoff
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
    }
    
    startHeartbeat() {
        // Clear existing interval if any
        if (this.heartbeatInterval) {
            clearInterval(this.heartbeatInterval);
        }
        
        // Send ping every 30 seconds
        this.heartbeatInterval = setInterval(() => {
            if (this.isConnected) {
                this.socket.emit('ping');
                this.log('Heartbeat ping sent');
                
                // Check if we've received a pong recently
                const timeSinceLastPong = Date.now() - this.lastPongTime;
                if (timeSinceLastPong > 60000) { // 1 minute timeout
                    this.log('WARNING: No pong received for 60 seconds');
                    this.updateStatus('Connection may be stale');
                }
            }
        }, 30000);
    }
    
    stopHeartbeat() {
        if (this.heartbeatInterval) {
            clearInterval(this.heartbeatInterval);
            this.heartbeatInterval = null;
        }
    }

    startRecording() {
        if (!this.isConnected || !this.mediaRecorder || this.isRecording) {
            return;
        }

        if (this.recordingMode === 'voice-activation' && this.isVoiceActivationActive) {
            // Stop voice activation
            this.stopRecording();
            return;
        }

        this.isRecording = true;
        this.audioChunks = [];
        
        // Reset debug tracking
        this.packetSequence = 0;
        this.totalBytesSent = 0;
        this.packetStats = [];
        this.startTime = Date.now();
        
        // Create recording session ID
        this.currentRecordingId = `rec_${Date.now()}`;
        
        this.log(`Starting recording... ID: ${this.currentRecordingId}`);
        
        // Start recording with timeslice for streaming
        // This will trigger ondataavailable every 100ms
        this.mediaRecorder.start(100);
        this.updateStatus('Recording...');
        this.updateRecordingButton();
        this.startAudioVisualization();
        
        if (this.recordingMode === 'voice-activation') {
            this.isVoiceActivationActive = true;
            // Auto-stop after silence detection (would need more sophisticated logic)
            setTimeout(() => {
                if (this.isVoiceActivationActive) {
                    this.stopRecording();
                }
            }, 10000); // Max 10 seconds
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
        
        // Log final stats
        this.log(`Recording stats - packets: ${this.packetSequence}, bytes: ${this.totalBytesSent}, duration: ${duration.toFixed(2)}s`);
        
        // Set timeout for server response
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
        // Check connection before sending
        if (!this.isConnected) {
            this.log('WARNING: Attempting to send audio while disconnected');
            return;
        }
        
        // Check buffer state
        this.checkSocketState();
        
        // Send blob directly without base64 conversion
        const requestId = `audio_${this.requestIdCounter++}_${Date.now()}`;
        const packet = {
            audio: blob,  // Send blob directly as binary data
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
        
        // Track this request
        this.pendingRequests.set(requestId, {
            type: 'audio_chunk',
            timestamp: Date.now(),
            sequence: packet.sequence
        });
        
        this.log(`Streaming binary packet ${packet.sequence} - ${blob.size} bytes - ID: ${requestId}`);
        
        // Send with acknowledgment callback
        this.socket.emit('audio_stream', packet, (ack) => {
            console.log(`Audio packet ${packet.sequence} acknowledged:`, ack);
            if (this.pendingRequests.has(requestId)) {
                const latency = Date.now() - this.pendingRequests.get(requestId).timestamp;
                this.log(`Packet ${packet.sequence} ACK latency: ${latency}ms`);
                this.pendingRequests.delete(requestId);
            }
        });
        
        // Also send a test echo
        if (packet.sequence === 0) {
            this.socket.emit('echo_test', { timestamp: Date.now() }, (response) => {
                console.log('Echo test response:', response);
                const latency = response ? Date.now() - response.timestamp : 'no response';
                this.log(`Echo test latency: ${latency}ms`);
            });
        }
    }
    
    processAudioChunks() {
        // Legacy method - no longer used for streaming
        if (this.audioChunks.length === 0) {
            this.log('No audio chunks to process');
            return;
        }
        
        this.log('Warning: processAudioChunks called but streaming is enabled');
        this.audioChunks = [];
    }

    startAudioVisualization() {
        if (!this.analyser) return;
        
        const draw = () => {
            if (!this.isRecording) return;
            
            const bufferLength = this.analyser.frequencyBinCount;
            const dataArray = new Uint8Array(bufferLength);
            this.analyser.getByteFrequencyData(dataArray);
            
            // Clear canvas
            this.canvasCtx.fillStyle = 'rgb(20, 20, 20)';
            this.canvasCtx.fillRect(0, 0, this.canvas.width / window.devicePixelRatio, this.canvas.height / window.devicePixelRatio);
            
            // Draw frequency bars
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
            
            // Update volume meter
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
        
        // Clear canvas
        this.canvasCtx.fillStyle = 'rgb(20, 20, 20)';
        this.canvasCtx.fillRect(0, 0, this.canvas.width / window.devicePixelRatio, this.canvas.height / window.devicePixelRatio);
        
        // Reset volume meter
        document.getElementById('volumeBar').style.width = '0%';
    }

    async playAudioResponse(audioData, format = 'mp3') {
        // Handle both base64 string (legacy) and binary blob data
        if (typeof audioData === 'string') {
            this.log(`Processing audio response - format: ${format}, base64 length: ${audioData.length}`);
        } else if (audioData instanceof Blob) {
            this.log(`Processing binary audio response - format: ${format}, blob size: ${audioData.size} bytes`);
        } else {
            this.log(`Processing binary audio response - format: ${format}, data length: ${audioData.length} bytes`);
        }
        
        // Check connection state
        if (!this.isConnected) {
            this.log('WARNING: Received audio response while disconnected, queuing anyway');
        }
        
        // Wait if queue is being modified
        while (this.audioQueueLock) {
            await new Promise(resolve => setTimeout(resolve, 10));
        }
        
        try {
            this.audioQueueLock = true;
            
            let audioBlob;
            
            if (typeof audioData === 'string') {
                // Legacy base64 handling
                const decodedData = atob(audioData);
                this.log(`Decoded audio data length: ${decodedData.length} bytes`);
                
                const audioArray = new Uint8Array(decodedData.length);
                for (let i = 0; i < decodedData.length; i++) {
                    audioArray[i] = decodedData.charCodeAt(i);
                }
                
                const mimeType = format === 'mp3' ? 'audio/mp3' : 'audio/mpeg';
                audioBlob = new Blob([audioArray], { type: mimeType });
            } else if (audioData instanceof Blob) {
                // Direct blob handling
                audioBlob = audioData;
            } else {
                // Binary data (ArrayBuffer, Uint8Array, etc.)
                const mimeType = format === 'mp3' ? 'audio/mp3' : 'audio/mpeg';
                audioBlob = new Blob([audioData], { type: mimeType });
            }
            
            this.log(`Created audio blob - size: ${audioBlob.size} bytes, type: ${audioBlob.type}`);
            
            const audioUrl = URL.createObjectURL(audioBlob);
            this.log(`Created audio URL: ${audioUrl}`);
            
            // Track URL for cleanup with size limit
            this.audioUrls.add(audioUrl);
            if (this.audioUrls.size > this.maxAudioUrls) {
                // Clean up oldest URLs
                const urlsToRemove = Array.from(this.audioUrls).slice(0, this.audioUrls.size - this.maxAudioUrls);
                urlsToRemove.forEach(url => {
                    URL.revokeObjectURL(url);
                    this.audioUrls.delete(url);
                    this.log(`Removed old audio URL to prevent memory leak: ${url}`);
                });
            }
            
            // Add to queue
            this.audioQueue.push(audioUrl);
            this.log(`Added to audio queue - queue length: ${this.audioQueue.length}`);
            
        } catch (error) {
            this.log(`ERROR in playAudioResponse: ${error.message}`);
            console.error('Full error:', error);
            this.showError(`Failed to process audio: ${error.message}`);
        } finally {
            this.audioQueueLock = false;
        }
        
        // Play next audio outside of lock
        this.playNextAudio();
    }

    async playNextAudio() {
        if (this.isPlayingAudio || this.audioQueue.length === 0) {
            this.log(`playNextAudio skipped - isPlaying: ${this.isPlayingAudio}, queue: ${this.audioQueue.length}`);
            return;
        }

        // Wait for queue lock
        while (this.audioQueueLock) {
            await new Promise(resolve => setTimeout(resolve, 10));
        }

        this.isPlayingAudio = true;
        const audioPlayer = document.getElementById('audioPlayer');
        
        if (!audioPlayer) {
            this.log('ERROR: Audio player element not found!');
            this.isPlayingAudio = false;
            return;
        }
        
        let audioUrl;
        try {
            this.audioQueueLock = true;
            audioUrl = this.audioQueue.shift();
        } finally {
            this.audioQueueLock = false;
        }
        
        if (!audioUrl) {
            this.isPlayingAudio = false;
            return;
        }
        
        this.log(`Playing audio from queue - URL: ${audioUrl}`);
        
        audioPlayer.volume = this.volume;
        audioPlayer.src = audioUrl;
        
        audioPlayer.onloadeddata = () => {
            this.log(`Audio loaded - duration: ${audioPlayer.duration}s`);
        };
        
        audioPlayer.onended = () => {
            this.log('Audio playback ended');
            this.isPlayingAudio = false;
            try {
                URL.revokeObjectURL(audioUrl);
                this.audioUrls.delete(audioUrl);
            } catch (e) {
                this.log(`Failed to revoke audio URL: ${e.message}`);
            }
            this.playNextAudio(); // Play next in queue
            this.updateStatus('Ready to listen');
        };
        
        audioPlayer.onerror = (e) => {
            this.log(`ERROR: Audio playback failed - ${e.type}`);
            console.error('Audio error details:', e);
            this.isPlayingAudio = false;
            try {
                URL.revokeObjectURL(audioUrl);
                this.audioUrls.delete(audioUrl);
            } catch (e) {
                this.log(`Failed to revoke audio URL: ${e.message}`);
            }
            this.playNextAudio();
        };
        
        this.log('Attempting to play audio...');
        audioPlayer.play().then(() => {
            this.log('Audio playback started successfully');
            this.updateStatus('Speaking...');
        }).catch(error => {
            this.log(`ERROR: Failed to start playback - ${error.name}: ${error.message}`);
            console.error('Play error:', error);
            
            // Check for autoplay policy issues
            if (error.name === 'NotAllowedError') {
                this.showError('Audio playback blocked. Please interact with the page first.');
            }
            
            this.isPlayingAudio = false;
            try {
                URL.revokeObjectURL(audioUrl);
                this.audioUrls.delete(audioUrl);
            } catch (e) {
                this.log(`Failed to revoke audio URL: ${e.message}`);
            }
            this.playNextAudio();
        });
    }
    
    cleanupAudioResources() {
        // Clean up all audio URLs
        this.audioUrls.forEach(url => {
            try {
                URL.revokeObjectURL(url);
                this.log(`Cleaned up audio URL: ${url}`);
            } catch (e) {
                this.log(`Failed to revoke URL: ${url}`);
            }
        });
        this.audioUrls.clear();
        
        // Clear audio queue
        this.audioQueue = [];
        this.isPlayingAudio = false;
        
        // Reset streaming state
        this.isReceivingStream = false;
        this.audioStreamChunks = [];
        this.currentAudioStream = null;
    }
    
    clearPendingRequests() {
        // Clear all pending requests and their timeouts
        this.responseTimeouts.forEach(timeout => clearTimeout(timeout));
        this.responseTimeouts.clear();
        
        const pendingCount = this.pendingRequests.size;
        if (pendingCount > 0) {
            this.log(`Clearing ${pendingCount} pending requests due to disconnection`);
            this.pendingRequests.clear();
        }
    }

    displayTranscription(text) {
        const transcriptionEl = document.getElementById('currentTranscription');
        transcriptionEl.innerHTML = `<strong>You:</strong> ${text}`;
        transcriptionEl.style.display = 'block';
    }

    displayAssistantResponse(text) {
        const responseEl = document.getElementById('currentResponse');
        responseEl.innerHTML = `<strong>Assistant:</strong> ${text}`;
        responseEl.style.display = 'block';
        
        // Add to conversation history
        this.addToConversationHistory(
            document.getElementById('currentTranscription').textContent.replace('You: ', ''),
            text
        );
        
        // Clear current interaction after delay
        setTimeout(() => {
            document.getElementById('currentTranscription').style.display = 'none';
            document.getElementById('currentResponse').style.display = 'none';
        }, 5000);
    }

    addToConversationHistory(userMessage, assistantMessage) {
        const historyEl = document.getElementById('conversationHistory');
        
        const messageEl = document.createElement('div');
        messageEl.className = 'conversation-turn';
        messageEl.innerHTML = `
            <div class="user-message">
                <strong>You:</strong> ${userMessage}
            </div>
            <div class="assistant-message">
                <strong>Assistant:</strong> ${assistantMessage}
            </div>
            <div class="timestamp">${new Date().toLocaleTimeString()}</div>
        `;
        
        historyEl.appendChild(messageEl);
        historyEl.scrollTop = historyEl.scrollHeight;
    }

    clearConversation() {
        document.getElementById('conversationHistory').innerHTML = '';
        document.getElementById('currentTranscription').style.display = 'none';
        document.getElementById('currentResponse').style.display = 'none';
        
        if (this.socket) {
            this.socket.emit('clear_conversation');
        }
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
        // Show a temporary message to the user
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
        if (this.debugMode) {
            const timestamp = new Date().toISOString();
            console.log(`[${timestamp}] [${this.sessionId ? this.sessionId.substr(0, 8) : 'NO_SESSION'}] ${message}`);
        }
    }
    
    isTypingInInput(element) {
        // Don't trigger spacebar recording if user is typing in input fields
        const inputTypes = ['input', 'textarea', 'select'];
        return inputTypes.includes(element.tagName.toLowerCase()) || 
               element.contentEditable === 'true';
    }
    
    setupAudioPlaybackUnlock() {
        // Some browsers require user interaction before playing audio
        let audioUnlocked = false;
        
        const unlockAudio = async () => {
            if (audioUnlocked) return;
            
            try {
                const audioPlayer = document.getElementById('audioPlayer');
                if (audioPlayer) {
                    // Create a tiny silent audio to unlock playback
                    audioPlayer.volume = 0;
                    await audioPlayer.play();
                    audioPlayer.pause();
                    audioPlayer.volume = this.volume;
                    
                    audioUnlocked = true;
                    this.log('Audio playback unlocked');
                    
                    // Remove listeners after unlock
                    document.removeEventListener('click', unlockAudio);
                    document.removeEventListener('touchstart', unlockAudio);
                    document.removeEventListener('keydown', unlockAudio);
                }
            } catch (error) {
                this.log('Failed to unlock audio: ' + error.message);
            }
        };
        
        // Add listeners for various user interactions
        document.addEventListener('click', unlockAudio, { once: true });
        document.addEventListener('touchstart', unlockAudio, { once: true });
        document.addEventListener('keydown', unlockAudio, { once: true });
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
                // Only use session ID if less than 1 hour old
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
        
        // Keep only the last 20 sessions
        if (this.sessionHistory.length > 20) {
            this.sessionHistory = this.sessionHistory.slice(-20);
        }
        
        this.saveSessionHistory(this.sessionHistory);
        this.log(`Added to session history: #${sessionNumber} (${sessionId.substr(0, 8)})`);
    }
    
    logServerInput(eventType, data) {
        try {
            const timestamp = new Date().toISOString();
            const sessionInfo = this.sessionId ? `[#${this.sessionNumber}:${this.sessionId.substr(0, 8)}]` : '[NO_SESSION]';
            
            // Create a sanitized version of the data for logging
            let sanitizedData = {};
            if (data && typeof data === 'object') {
                sanitizedData = { ...data };
                
                // Truncate large audio data fields for logging
                if (sanitizedData.audio && typeof sanitizedData.audio === 'string') {
                    sanitizedData.audio = `<audio_data:${sanitizedData.audio.length}_chars>`;
                }
                
                // Truncate long text fields
                if (sanitizedData.text && sanitizedData.text.length > 100) {
                    sanitizedData.text = sanitizedData.text.substring(0, 100) + '...';
                }
            }
            
            // Log to console with comprehensive details
            console.log(`[SERVER_INPUT] ${timestamp} ${sessionInfo} ${eventType}:`, sanitizedData);
            
            // Also log to the internal log for debugging
            this.log(`SERVER_INPUT[${eventType}]: ${JSON.stringify(sanitizedData)}`);
            
        } catch (error) {
            console.error('Error in logServerInput:', error);
            this.log(`ERROR: Failed to log server input for ${eventType}`);
        }
    }
    
    setInputEnabled(enabled) {
        // Enable or disable input controls based on processing state
        const recordButton = document.getElementById('recordButton');
        if (recordButton) {
            recordButton.disabled = !enabled;
            
            // Update visual state
            if (!enabled) {
                recordButton.classList.add('disabled');
            } else {
                recordButton.classList.remove('disabled');
            }
        }
        
        // Also prevent recording if disabled
        if (!enabled && this.isRecording) {
            this.stopRecording();
        }
        
        this.log(`Input ${enabled ? 'enabled' : 'disabled'}`);
    }
    
    updateProcessingIndicator(show, stage = '') {
        // Update visual processing indicator
        let indicator = document.getElementById('processingIndicator');
        
        // Create indicator if it doesn't exist
        if (!indicator) {
            indicator = document.createElement('div');
            indicator.id = 'processingIndicator';
            indicator.className = 'processing-indicator';
            indicator.innerHTML = `
                <div class="spinner"></div>
                <span class="processing-text"></span>
            `;
            
            // Add to status area
            const statusArea = document.querySelector('.status-bar') || document.body;
            statusArea.appendChild(indicator);
        }
        
        const processingText = indicator.querySelector('.processing-text');
        
        if (show) {
            indicator.style.display = 'flex';
            
            // Update text based on stage
            switch(stage) {
                case 'transcribing':
                    processingText.textContent = 'Transcribing...';
                    break;
                case 'thinking':
                    processingText.textContent = 'Thinking...';
                    break;
                case 'speaking':
                    processingText.textContent = 'Generating speech...';
                    break;
                default:
                    processingText.textContent = 'Processing...';
            }
        } else {
            indicator.style.display = 'none';
        }
    }
    
    // Diagnostic methods
    checkSocketState() {
        if (!this.socket) {
            console.log('Socket not initialized');
            return;
        }
        
        console.log('=== Socket State Check ===');
        console.log('Socket connected:', this.socket.connected);
        console.log('Socket ID:', this.socket.id);
        
        if (this.socket.io && this.socket.io.engine) {
            console.log('Transport:', this.socket.io.engine.transport?.name);
            console.log('Ready state:', this.socket.io.engine.readyState);
            console.log('Write buffer length:', this.socket.io.engine.writeBuffer?.length);
            
            if (this.socket.io.engine.transport?.ws) {
                const ws = this.socket.io.engine.transport.ws;
                console.log('WebSocket readyState:', ws.readyState);
                console.log('WebSocket bufferedAmount:', ws.bufferedAmount);
            }
        }
        
        // Check event listeners
        const events = this.socket._callbacks || {};
        console.log('Registered event count:', Object.keys(events).length);
        console.log('Registered events:', Object.keys(events));
        
        // Check for buffer overflow
        this.checkAndClearBuffer();
    }
    
    checkAndClearBuffer() {
        if (this.socket?.io?.engine?.transport?.ws) {
            const ws = this.socket.io.engine.transport.ws;
            if (ws.bufferedAmount > 1024 * 1024) { // 1MB
                console.warn('WebSocket buffer full:', ws.bufferedAmount);
                this.log(`WARNING: WebSocket buffer overflow detected: ${ws.bufferedAmount} bytes`);
                
                // Force reconnect
                console.log('Forcing reconnection due to buffer overflow');
                this.socket.disconnect();
                setTimeout(() => this.socket.connect(), 1000);
            }
        }
    }
    
    handleAudioChunk(data) {
        /**
         * Handle incoming audio chunk from continuous MP3 stream.
         * Accumulates byte chunks and reconstructs complete MP3 for playback.
         */
        
        if (data.chunk_type === 'stream_complete') {
            // Stream completion signal
            this.log('Received stream completion signal');
            this.finalizeAudioStream();
            return;
        }
        
        if (data.chunk_type === 'mp3_bytes') {
            // MP3 byte chunk - accumulate for reconstruction
            if (!this.isReceivingStream) {
                this.log('Starting new audio stream reconstruction');
                this.isReceivingStream = true;
                this.audioStreamChunks = [];
            }
            
            this.log(`Accumulating MP3 chunk: ${data.chunk_size} bytes (total chunks: ${this.audioStreamChunks.length + 1})`);
            this.audioStreamChunks.push(data.audio);
            
            return;
        }
        
        this.log(`Unknown chunk type: ${data.chunk_type}`);
    }
    
    async finalizeAudioStream() {
        /**
         * Reconstruct complete MP3 from accumulated byte chunks and queue for playback.
         */
        
        if (!this.isReceivingStream || this.audioStreamChunks.length === 0) {
            this.log('No audio stream to finalize');
            return;
        }
        
        try {
            // Calculate total size
            const totalSize = this.audioStreamChunks.reduce((sum, chunk) => {
                return sum + (chunk.byteLength || chunk.length);
            }, 0);
            
            this.log(`Reconstructing MP3 from ${this.audioStreamChunks.length} chunks, total size: ${totalSize} bytes`);
            
            // Concatenate all chunks into single Uint8Array
            let offset = 0;
            const completeAudio = new Uint8Array(totalSize);
            
            for (const chunk of this.audioStreamChunks) {
                const chunkArray = chunk instanceof Uint8Array ? chunk : new Uint8Array(chunk);
                completeAudio.set(chunkArray, offset);
                offset += chunkArray.length;
            }
            
            this.log(`Reconstructed complete MP3: ${completeAudio.length} bytes`);
            
            // Create blob and queue for playback
            const audioBlob = new Blob([completeAudio], { type: 'audio/mp3' });
            await this.queueReconstructedAudio(audioBlob);
            
        } catch (error) {
            this.log(`ERROR reconstructing audio stream: ${error.message}`);
            console.error('Audio reconstruction error:', error);
            this.showError(`Failed to reconstruct audio: ${error.message}`);
        } finally {
            // Reset stream state
            this.isReceivingStream = false;
            this.audioStreamChunks = [];
        }
    }
    
    async queueReconstructedAudio(audioBlob) {
        /**
         * Queue reconstructed audio blob for playback.
         */
        
        // Wait if queue is being modified
        while (this.audioQueueLock) {
            await new Promise(resolve => setTimeout(resolve, 10));
        }
        
        try {
            this.audioQueueLock = true;
            
            this.log(`Queueing reconstructed audio blob - size: ${audioBlob.size} bytes`);
            
            const audioUrl = URL.createObjectURL(audioBlob);
            this.log(`Created audio URL: ${audioUrl}`);
            
            // Track URL for cleanup with size limit
            this.audioUrls.add(audioUrl);
            if (this.audioUrls.size > this.maxAudioUrls) {
                // Clean up oldest URLs
                const urlsToRemove = Array.from(this.audioUrls).slice(0, this.audioUrls.size - this.maxAudioUrls);
                urlsToRemove.forEach(url => {
                    URL.revokeObjectURL(url);
                    this.audioUrls.delete(url);
                    this.log(`Removed old audio URL to prevent memory leak: ${url}`);
                });
            }
            
            // Add to queue
            this.audioQueue.push(audioUrl);
            this.log(`Added reconstructed audio to queue - queue length: ${this.audioQueue.length}`);
            
        } finally {
            this.audioQueueLock = false;
        }
        
        // Play next audio outside of lock
        this.playNextAudio();
    }

    startDiagnostics() {
        // Run diagnostics every 5 seconds
        setInterval(() => {
            if (this.debugMode && this.isConnected) {
                console.log('=== Periodic Diagnostics ===');
                this.checkSocketState();
                
                // Check pending requests
                if (this.pendingRequests.size > 0) {
                    console.log(`Pending requests: ${this.pendingRequests.size}`);
                    this.pendingRequests.forEach((req, id) => {
                        const age = Date.now() - req.timestamp;
                        console.log(`  - ${id}: ${req.type} (${age}ms old)`);
                    });
                }
                
                // Check audio queue
                console.log(`Audio queue length: ${this.audioQueue.length}`);
                console.log(`Is playing audio: ${this.isPlayingAudio}`);
                console.log(`Is receiving stream: ${this.isReceivingStream}`);
                console.log(`Stream chunks accumulated: ${this.audioStreamChunks.length}`);
            }
        }, 5000);
        
        // Add a manual diagnostic trigger
        window.checkSocketState = () => this.checkSocketState();
        window.forceReconnect = () => {
            console.log('Forcing reconnection...');
            this.socket.disconnect();
            setTimeout(() => this.socket.connect(), 500);
        };
        
        console.log('Diagnostics started. Use window.checkSocketState() to manually check state.');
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
});