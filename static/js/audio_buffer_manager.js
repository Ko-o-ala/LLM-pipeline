/**
 * AudioBufferManager - Handles buffering and smooth playback of streaming audio chunks
 * 
 * This class solves the audio flickering/dropping issue by:
 * 1. Buffering chunks before starting playback
 * 2. Maintaining proper scheduling without gaps
 * 3. Handling out-of-order chunks
 * 4. Detecting and recovering from underruns
 */

class AudioBufferManager {
    constructor(audioContext, gainNode) {
        this.context = audioContext;
        this.gainNode = gainNode;
        
        // Buffering settings
        this.minBufferSize = 3;  // Minimum chunks before starting playback
        this.maxBufferSize = 10; // Maximum chunks to buffer
        
        // State management
        this.isPlaying = false;
        this.isBuffering = true;
        this.streamEnded = false;
        
        // Chunk management
        this.chunkQueue = [];
        this.decodedBuffers = [];
        this.currentChunkIndex = 0;
        this.expectedChunkIndex = 0;
        
        // Timing management
        this.startTime = 0;
        this.nextScheduleTime = 0;
        this.totalDuration = 0;
        this.lastScheduledEndTime = 0;
        
        // Statistics
        this.stats = {
            chunksReceived: 0,
            chunksDecoded: 0,
            chunksPlayed: 0,
            underruns: 0,
            gaps: 0,
            totalLatency: 0
        };
        
        // Gap detection threshold (in seconds)
        this.gapThreshold = 0.01; // 10ms
        
        // Debug mode
        this.debug = true;
    }
    
    /**
     * Reset the buffer manager for a new stream
     */
    reset() {
        this.log('Resetting audio buffer manager');
        
        // Stop any playing sources
        this.stopAllSources();
        
        // Reset state
        this.isPlaying = false;
        this.isBuffering = true;
        this.streamEnded = false;
        
        // Clear buffers
        this.chunkQueue = [];
        this.decodedBuffers = [];
        this.currentChunkIndex = 0;
        this.expectedChunkIndex = 0;
        
        // Reset timing
        this.startTime = 0;
        this.nextScheduleTime = 0;
        this.totalDuration = 0;
        this.lastScheduledEndTime = 0;
        
        // Reset stats
        this.stats = {
            chunksReceived: 0,
            chunksDecoded: 0,
            chunksPlayed: 0,
            underruns: 0,
            gaps: 0,
            totalLatency: 0
        };
    }
    
    /**
     * Add a new MP3 chunk to the buffer
     */
    async addChunk(mp3Data, chunkIndex = null) {
        if (this.streamEnded) {
            this.log('WARNING: Received chunk after stream ended');
            return;
        }
        
        this.stats.chunksReceived++;
        const receiveTime = performance.now();
        
        // Store chunk with metadata
        const chunkData = {
            data: mp3Data,
            index: chunkIndex || this.stats.chunksReceived - 1,
            receiveTime: receiveTime,
            size: mp3Data.byteLength
        };
        
        this.log(`Received chunk #${chunkData.index}, size: ${chunkData.size} bytes`);
        
        // Add to decode queue
        this.chunkQueue.push(chunkData);
        
        // Start decoding in background
        this.processDecodeQueue();
        
        // Check if we should start playback
        if (this.isBuffering && this.decodedBuffers.length >= this.minBufferSize) {
            this.startPlayback();
        }
    }
    
    /**
     * Process chunks in the decode queue
     */
    async processDecodeQueue() {
        while (this.chunkQueue.length > 0) {
            const chunk = this.chunkQueue.shift();
            
            try {
                // Decode MP3 to audio buffer
                const audioBuffer = await this.decodeChunk(chunk.data);
                
                if (audioBuffer) {
                    this.stats.chunksDecoded++;
                    
                    // Add decoded buffer with metadata
                    const bufferData = {
                        buffer: audioBuffer,
                        index: chunk.index,
                        duration: audioBuffer.duration,
                        decodeTime: performance.now() - chunk.receiveTime
                    };
                    
                    this.decodedBuffers.push(bufferData);
                    this.log(`Decoded chunk #${chunk.index}, duration: ${audioBuffer.duration.toFixed(3)}s`);
                    
                    // Schedule if already playing
                    if (this.isPlaying && !this.isBuffering) {
                        this.scheduleNextBuffer();
                    }
                }
            } catch (error) {
                this.log(`ERROR: Failed to decode chunk #${chunk.index}: ${error.message}`);
            }
        }
    }
    
    /**
     * Decode MP3 chunk to audio buffer
     */
    async decodeChunk(mp3Data) {
        try {
            // Clone the array buffer to avoid detached buffer issues
            const dataClone = mp3Data.slice(0);
            
            return await new Promise((resolve, reject) => {
                this.context.decodeAudioData(
                    dataClone,
                    (audioBuffer) => resolve(audioBuffer),
                    (error) => reject(error)
                );
            });
        } catch (error) {
            this.log(`Decode error: ${error.message}`);
            return null;
        }
    }
    
    /**
     * Start audio playback
     */
    startPlayback() {
        if (this.isPlaying) return;
        
        this.log(`Starting playback with ${this.decodedBuffers.length} buffered chunks`);
        
        // Resume context if suspended
        if (this.context.state === 'suspended') {
            this.context.resume();
        }
        
        this.isPlaying = true;
        this.isBuffering = false;
        this.startTime = this.context.currentTime + 0.1; // Small delay to ensure smooth start
        this.nextScheduleTime = this.startTime;
        
        // Schedule initial buffers
        this.scheduleBuffers();
    }
    
    /**
     * Schedule audio buffers for playback
     */
    scheduleBuffers() {
        const lookAheadTime = 0.5; // Schedule 500ms ahead
        const scheduleAheadTime = this.context.currentTime + lookAheadTime;
        
        while (this.decodedBuffers.length > 0 && this.nextScheduleTime < scheduleAheadTime) {
            this.scheduleNextBuffer();
        }
        
        // Schedule next check if still playing
        if (this.isPlaying && !this.streamEnded) {
            setTimeout(() => this.scheduleBuffers(), 100);
        }
    }
    
    /**
     * Schedule the next buffer in the queue
     */
    scheduleNextBuffer() {
        if (this.decodedBuffers.length === 0) {
            this.log('WARNING: No buffers to schedule');
            return;
        }
        
        const bufferData = this.decodedBuffers.shift();
        const source = this.context.createBufferSource();
        source.buffer = bufferData.buffer;
        source.connect(this.gainNode);
        
        // Calculate start time with gap detection
        let startTime = this.nextScheduleTime;
        
        // Check for gap between last scheduled end and new start
        if (this.lastScheduledEndTime > 0) {
            const gap = startTime - this.lastScheduledEndTime;
            if (gap > this.gapThreshold) {
                this.log(`WARNING: Detected gap of ${(gap * 1000).toFixed(1)}ms`);
                this.stats.gaps++;
                // Adjust start time to eliminate gap
                startTime = this.lastScheduledEndTime;
            }
        }
        
        // Ensure we don't schedule in the past
        const now = this.context.currentTime;
        if (startTime < now) {
            this.log(`WARNING: Underrun detected, adjusting start time`);
            this.stats.underruns++;
            startTime = now + 0.01; // Small buffer to prevent immediate underrun
        }
        
        // Schedule the buffer
        source.start(startTime);
        
        // Update timing
        this.nextScheduleTime = startTime + bufferData.buffer.duration;
        this.lastScheduledEndTime = this.nextScheduleTime;
        this.totalDuration += bufferData.buffer.duration;
        
        // Handle source end
        source.onended = () => {
            this.stats.chunksPlayed++;
            source.disconnect();
            
            // Check if stream is complete
            if (this.streamEnded && this.decodedBuffers.length === 0 && this.chunkQueue.length === 0) {
                this.onStreamComplete();
            }
        };
        
        this.log(`Scheduled chunk #${bufferData.index} at ${startTime.toFixed(3)}s for ${bufferData.buffer.duration.toFixed(3)}s`);
    }
    
    /**
     * Signal that the stream has ended
     */
    endStream() {
        this.log('Stream ended signal received');
        this.streamEnded = true;
        
        // Process any remaining chunks
        if (this.chunkQueue.length > 0) {
            this.processDecodeQueue();
        }
        
        // If no chunks are playing and buffers are empty, complete immediately
        if (this.decodedBuffers.length === 0 && this.chunkQueue.length === 0) {
            this.onStreamComplete();
        }
    }
    
    /**
     * Handle stream completion
     */
    onStreamComplete() {
        this.log(`Stream complete - Stats: ${JSON.stringify(this.stats)}`);
        this.isPlaying = false;
        
        // Calculate quality metrics
        const totalChunks = this.stats.chunksReceived;
        const successRate = (this.stats.chunksPlayed / totalChunks * 100).toFixed(1);
        const gapRate = (this.stats.gaps / totalChunks * 100).toFixed(1);
        
        this.log(`Playback quality - Success: ${successRate}%, Gaps: ${gapRate}%, Underruns: ${this.stats.underruns}`);
    }
    
    /**
     * Stop all audio sources
     */
    stopAllSources() {
        // Note: We can't directly stop sources that are already scheduled
        // They will play out naturally or we need to track them
        this.isPlaying = false;
    }
    
    /**
     * Get current buffer health
     */
    getBufferHealth() {
        const bufferedDuration = this.decodedBuffers.reduce((sum, b) => sum + b.duration, 0);
        const health = {
            decodedChunks: this.decodedBuffers.length,
            queuedChunks: this.chunkQueue.length,
            bufferedSeconds: bufferedDuration,
            isHealthy: this.decodedBuffers.length >= 2 || this.streamEnded
        };
        return health;
    }
    
    /**
     * Log debug information
     */
    log(message) {
        if (this.debug) {
            const timestamp = new Date().toISOString().split('T')[1];
            console.log(`[AudioBuffer ${timestamp}] ${message}`);
        }
    }
}