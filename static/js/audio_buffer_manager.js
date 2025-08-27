/**
 * AudioBufferManager - Handles buffering and smooth playback of streaming audio chunks
 * 
 * This class solves the audio flickering/dropping issue by:
 * 1. Buffering chunks before starting playback
 * 2. Maintaining proper scheduling without gaps
 * 3. Handling out-of-order chunks with reordering
 * 4. Detecting and recovering from underruns
 * 5. Sorting packets by sequence number
 */

class AudioBufferManager {
    constructor(audioContext, gainNode) {
        this.context = audioContext;
        this.gainNode = gainNode;
        
        // Buffering settings - increased for better stability
        this.minBufferSize = 5;  // Minimum chunks before starting playback
        this.maxBufferSize = 30; // Maximum chunks to buffer
        this.reorderWindowSize = 15; // Window for reordering out-of-order packets
        
        // State management
        this.isPlaying = false;
        this.isBuffering = true;
        this.streamEnded = false;
        
        // Chunk management with sorting
        this.chunkQueue = [];  // Raw chunks awaiting decode (sorted)
        this.decodedBuffers = [];  // Decoded and sorted buffers ready to play
        this.currentChunkIndex = 0;
        this.expectedChunkIndex = 0;
        this.receivedIndices = new Set();  // Track received chunk indices
        this.reorderBuffer = new Map();  // Buffer for out-of-order chunks
        
        // Timing management
        this.startTime = 0;
        this.nextScheduleTime = 0;
        this.lastScheduledEndTime = 0;
        this.totalDuration = 0;

        // Audio schedule
        this.scheduledSources = new Set();
        this.lastScheduledSource = null;
        
        // Statistics
        this.stats = {
            chunksReceived: 0,
            chunksDecoded: 0,
            chunksPlayed: 0,
            underruns: 0,
            gaps: 0,
            totalLatency: 0,
            outOfOrder: 0,
            duplicates: 0,
            missingChunks: 0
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

        // Stop and disconnect all scheduled sources
        this.scheduledSources.forEach(source => {
            try {
                source.stop();
                source.disconnect();
            } catch (e) {
                // Source might already be stopped
            }
        });
        this.scheduledSources.clear();
        this.lastScheduledSource = null;
        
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
        this.lastScheduledEndTime = 0;
        this.totalDuration = 0;
        
        // Reset stats
        this.stats = {
            chunksReceived: 0,
            chunksDecoded: 0,
            chunksPlayed: 0,
            underruns: 0,
            gaps: 0,
            totalLatency: 0,
            outOfOrder: 0,
            duplicates: 0,
            missingChunks: 0
        };
        
        // Clear tracking
        this.receivedIndices.clear();
        this.reorderBuffer.clear();
    }
    
    /**
     * Add a new MP3 chunk to the buffer with reordering support
     */
    async addChunk(mp3Data, chunkIndex = null) {
        if (this.streamEnded) {
            this.log('WARNING: Received chunk after stream ended');
            return;
        }
        
        this.stats.chunksReceived++;
        const receiveTime = performance.now();
        
        // Use provided index or fall back to sequence
        const index = chunkIndex !== null ? chunkIndex : this.stats.chunksReceived - 1;
        
        // Check for duplicates
        if (this.receivedIndices.has(index)) {
            this.log(`WARNING: Duplicate chunk #${index} received, ignoring`);
            this.stats.duplicates++;
            return;
        }
        
        this.receivedIndices.add(index);
        
        // Store chunk with metadata
        const chunkData = {
            data: mp3Data,
            index: index,
            receiveTime: receiveTime,
            size: mp3Data.byteLength,
            timestamp: receiveTime  // For sorting
        };
        
        this.log(`Received chunk #${index}, size: ${chunkData.size} bytes, expected: ${this.expectedChunkIndex}`);
        
        // Check if chunk is out of order
        if (index !== this.expectedChunkIndex) {
            this.stats.outOfOrder++;
            
            // If it's a future chunk, store in reorder buffer
            if (index > this.expectedChunkIndex) {
                this.log(`Out-of-order chunk: expected #${this.expectedChunkIndex}, got #${index} - buffering`);
                this.reorderBuffer.set(index, chunkData);
                
                // Check if buffer is getting too large
                if (this.reorderBuffer.size > this.reorderWindowSize) {
                    this.log(`WARNING: Reorder buffer too large (${this.reorderBuffer.size}), processing oldest chunks`);
                    this.forceProcessReorderBuffer();
                }
                return;
            }
            // If it's an old chunk, it might be a late arrival - log and discard
            else {
                this.log(`Late arrival chunk #${index}, expected #${this.expectedChunkIndex} - discarding`);
                return;
            }
        }
        
        // Process this chunk and any sequential chunks from reorder buffer
        this.processChunkInOrder(chunkData);
        this.processReorderBuffer();
        
        // Check if we should start playback
        if (this.isBuffering && this.decodedBuffers.length >= this.minBufferSize) {
            this.startPlayback();
        }
    }
    
    /**
     * Process chunk in expected order
     */
    processChunkInOrder(chunkData) {
        // Add to decode queue
        this.chunkQueue.push(chunkData);
        
        // Update expected index
        if (chunkData.index === this.expectedChunkIndex) {
            this.expectedChunkIndex++;
        }
        
        // Start decoding
        this.processDecodeQueue();
    }
    
    /**
     * Process any sequential chunks from reorder buffer
     */
    processReorderBuffer() {
        let processed = 0;
        while (this.reorderBuffer.has(this.expectedChunkIndex)) {
            const chunk = this.reorderBuffer.get(this.expectedChunkIndex);
            this.reorderBuffer.delete(this.expectedChunkIndex);
            
            this.log(`Processing reordered chunk #${this.expectedChunkIndex} from buffer`);
            this.processChunkInOrder(chunk);
            processed++;
        }
        
        if (processed > 0) {
            this.log(`Processed ${processed} sequential chunks from reorder buffer`);
        }
    }
    
    /**
     * Force process reorder buffer when it gets too large
     */
    forceProcessReorderBuffer() {
        const sortedIndices = Array.from(this.reorderBuffer.keys()).sort((a, b) => a - b);
        const toProcess = Math.min(5, this.reorderBuffer.size - this.reorderWindowSize);
        
        for (let i = 0; i < toProcess; i++) {
            const idx = sortedIndices[i];
            const chunk = this.reorderBuffer.get(idx);
            this.reorderBuffer.delete(idx);
            
            // Check for missing chunks
            if (idx > this.expectedChunkIndex) {
                const missing = idx - this.expectedChunkIndex;
                this.log(`WARNING: Skipping ${missing} missing chunks (${this.expectedChunkIndex} to ${idx - 1})`);
                this.stats.missingChunks += missing;
                this.expectedChunkIndex = idx;
            }
            
            this.processChunkInOrder(chunk);
        }
    }
    
    /**
     * Process chunks in the decode queue with sorting
     */
    async processDecodeQueue() {
        // Sort queue by index before processing
        this.chunkQueue.sort((a, b) => a.index - b.index);
        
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
                    
                    // Insert in sorted order
                    this.insertSorted(bufferData);
                    this.log(`Decoded chunk #${chunk.index}, duration: ${audioBuffer.duration.toFixed(3)}s`);
                    
                    // Schedule if already playing
                    if (this.isPlaying && !this.isBuffering) {
                        this.scheduleBuffers();
                    }
                }
            } catch (error) {
                this.log(`ERROR: Failed to decode chunk #${chunk.index}: ${error.message}`);
            }
        }
    }
    
    /**
     * Insert buffer in sorted order by index
     */
    insertSorted(bufferData) {
        // Find insertion point
        let insertIndex = this.decodedBuffers.findIndex(b => b.index > bufferData.index);
        
        if (insertIndex === -1) {
            // Append to end
            this.decodedBuffers.push(bufferData);
        } else {
            // Insert at correct position
            this.decodedBuffers.splice(insertIndex, 0, bufferData);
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
        
        // Continue scheduling if playing OR if stream ended but buffers remain
        if (this.isPlaying && (!this.streamEnded || this.decodedBuffers.length > 0)) {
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

        // Track this source
        this.scheduledSources.add(source);
        this.lastScheduledSource = source;
        
        // Update timing
        this.nextScheduleTime = startTime + bufferData.buffer.duration;
        this.lastScheduledEndTime = this.nextScheduleTime;
        this.totalDuration += bufferData.buffer.duration;
        
        // Handle source end
        source.onended = () => {
            this.stats.chunksPlayed++;
            source.disconnect();
            
            // Remove from tracking
            this.scheduledSources.delete(source);

            // Only check for completion if this was the last source
            if (this.streamEnded &&
                source === this.lastScheduledSource &&
                this.scheduledSources.size === 0 &&
                this.decodedBuffers.length === 0 &&
                this.chunkQueue.length === 0 &&
                this.reorderBuffer.size === 0) {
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
        
        // Process any remaining reordered chunks
        if (this.reorderBuffer.size > 0) {
            this.log(`Processing ${this.reorderBuffer.size} remaining reordered chunks`);
            // Force process all remaining chunks in order
            const sortedIndices = Array.from(this.reorderBuffer.keys()).sort((a, b) => a - b);
            for (const idx of sortedIndices) {
                const chunk = this.reorderBuffer.get(idx);
                this.reorderBuffer.delete(idx);
                
                // Track missing chunks
                if (idx > this.expectedChunkIndex) {
                    const missing = idx - this.expectedChunkIndex;
                    this.log(`WARNING: ${missing} chunks missing at end (${this.expectedChunkIndex} to ${idx - 1})`);
                    this.stats.missingChunks += missing;
                    this.expectedChunkIndex = idx;
                }
                
                this.processChunkInOrder(chunk);
            }
        }
        
        // Process any remaining chunks in decode queue
        if (this.chunkQueue.length > 0) {
            this.processDecodeQueue();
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
        const successRate = totalChunks > 0 ? (this.stats.chunksPlayed / totalChunks * 100).toFixed(1) : 0;
        const gapRate = totalChunks > 0 ? (this.stats.gaps / totalChunks * 100).toFixed(1) : 0;
        
        this.log(`Playback quality - Success: ${successRate}%, Gaps: ${gapRate}%, Underruns: ${this.stats.underruns}, Out-of-order: ${this.stats.outOfOrder}, Duplicates: ${this.stats.duplicates}, Missing: ${this.stats.missingChunks}`);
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
            reorderBufferSize: this.reorderBuffer.size,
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