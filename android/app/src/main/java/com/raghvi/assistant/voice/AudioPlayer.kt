package com.raghvi.assistant.voice

import android.content.Context
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import java.io.File
import java.io.FileOutputStream

data class AudioPlaybackState(
    val isPlaying: Boolean = false,
    val activeMessageId: String? = null,
    val errorMessage: String? = null
)

/**
 * Plays Raghvi's voice replies. All work runs on the main thread, so the SSE coroutine and
 * MediaPlayer callbacks never race. Playback takes duckable audio focus (see
 * [ReplyAudioFocus]) and gives it back when it ends.
 *
 * Every playback's `onFinished` runs exactly once, however it ends: finished, failed,
 * stopped, or replaced by another playback. Callers waiting on it are never left hanging.
 */
object AudioPlayer {
    private const val TAG = "RaghviAudioPlayer"
    private var mediaPlayer: MediaPlayer? = null
    private var currentTempFile: File? = null
    private var appContext: Context? = null

    private val mainHandler = Handler(Looper.getMainLooper())

    // The callback of whatever is playing now (single clip or queue). Cleared when invoked.
    private var onFinished: (() -> Unit)? = null

    // Sequential playback queue (live streaming, and replaying a streamed message).
    private val queue = ArrayDeque<ByteArray>()
    private var queueActive = false
    private var queuePlaying = false

    private val _playbackState = MutableStateFlow(AudioPlaybackState())
    val playbackState: StateFlow<AudioPlaybackState> = _playbackState.asStateFlow()

    /** Decodes a Base64 clip, caches it and plays it. */
    fun playBase64(
        context: Context,
        messageId: String,
        base64Audio: String,
        onFinished: () -> Unit = {}
    ) {
        mainHandler.post {
            stopInternal()
            appContext = context.applicationContext
            this.onFinished = onFinished
            val bytes = runCatching { Base64.decode(base64Audio, Base64.DEFAULT) }.getOrNull()
            if (bytes == null || bytes.isEmpty()) {
                fail("Empty audio payload")
                return@post
            }
            _playbackState.update { it.copy(isPlaying = true, activeMessageId = messageId, errorMessage = null) }
            startPlayer(context, bytes, prefix = "raghvi_voice_") {
                stopInternal()
            }
        }
    }

    /** Begin a new sequential playback session for [messageId]; clears any prior audio. */
    fun beginStream(context: Context, messageId: String, onFinished: () -> Unit = {}) {
        mainHandler.post {
            stopInternal()
            appContext = context.applicationContext
            this.onFinished = onFinished
            queueActive = true
            queuePlaying = false
            _playbackState.update { it.copy(isPlaying = true, activeMessageId = messageId, errorMessage = null) }
        }
    }

    /** Add one Base64 audio clip to the current session; starts playback if idle. */
    fun enqueueStream(base64Audio: String?) {
        if (base64Audio.isNullOrBlank()) return
        mainHandler.post {
            if (!queueActive) return@post
            val bytes = runCatching { Base64.decode(base64Audio, Base64.DEFAULT) }
                .onFailure { Log.w(TAG, "Failed to decode streamed audio chunk", it) }
                .getOrNull()
            if (bytes == null || bytes.isEmpty()) return@post
            queue.addLast(bytes)
            if (!queuePlaying) playNextInQueue()
        }
    }

    /** Signal that no more clips will arrive; finishes once the queue drains. */
    fun endStream() {
        mainHandler.post {
            queueActive = false
            if (!queuePlaying && queue.isEmpty()) stopInternal()
        }
    }

    /** Replay a streamed message's sentences in order. */
    fun playChunks(context: Context, messageId: String, chunks: List<String>) {
        beginStream(context, messageId)
        chunks.forEach { enqueueStream(it) }
        endStream()
    }

    private fun playNextInQueue() {
        val ctx = appContext
        val bytes = queue.removeFirstOrNull()
        if (bytes == null || ctx == null) {
            queuePlaying = false
            if (!queueActive) stopInternal()
            return
        }
        queuePlaying = true
        startPlayer(ctx, bytes, prefix = "raghvi_stream_") {
            releaseCurrentPlayer()
            mainHandler.post { playNextInQueue() }
        }
    }

    /** Plays one clip; [onClipDone] runs when it completes or fails. */
    private fun startPlayer(context: Context, bytes: ByteArray, prefix: String, onClipDone: () -> Unit) {
        // Don't talk over a phone call or another app that holds focus for real.
        if (!ReplyAudioFocus.acquire(context) { mainHandler.post { stopInternal() } }) {
            fail("Can't play right now: another app is using audio")
            return
        }
        try {
            val tempFile = File.createTempFile(prefix, ".wav", context.cacheDir)
            FileOutputStream(tempFile).use { it.write(bytes); it.flush() }
            currentTempFile = tempFile
            mediaPlayer = MediaPlayer().apply {
                setAudioAttributes(ReplyAudioFocus.attributes)
                setDataSource(tempFile.absolutePath)
                setOnPreparedListener { it.start() }
                setOnCompletionListener { onClipDone() }
                setOnErrorListener { _, what, extra ->
                    Log.e(TAG, "MediaPlayer error: what=$what extra=$extra")
                    _playbackState.update { it.copy(errorMessage = "Audio playback failed (code $what)") }
                    onClipDone()
                    true
                }
                prepareAsync()
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to play audio", e)
            _playbackState.update { it.copy(errorMessage = "We couldn't play that voice message.") }
            onClipDone()
        }
    }

    private fun fail(message: String) {
        _playbackState.update { it.copy(errorMessage = message) }
        stopInternal()
    }

    private fun releaseCurrentPlayer() {
        try {
            mediaPlayer?.let {
                if (it.isPlaying) it.stop()
                it.reset()
                it.release()
            }
        } catch (e: Exception) {
            Log.w(TAG, "Exception releasing player", e)
        } finally {
            mediaPlayer = null
        }
        runCatching { currentTempFile?.delete() }
        currentTempFile = null
    }

    /** Stops audio playback and clears temp resources (including any active queue). */
    fun stop() {
        mainHandler.post { stopInternal() }
    }

    /** Ends whatever is playing, gives back audio focus and runs its onFinished once. */
    private fun stopInternal() {
        queue.clear()
        queueActive = false
        queuePlaying = false
        releaseCurrentPlayer()
        ReplyAudioFocus.release()
        _playbackState.update { it.copy(isPlaying = false, activeMessageId = null) }
        val finished = onFinished
        onFinished = null
        finished?.invoke()
    }

    /** Toggle play/stop for a specific message. */
    fun togglePlay(
        context: Context,
        messageId: String,
        base64Audio: String,
        onFinished: () -> Unit = {}
    ) {
        if (_playbackState.value.isPlaying && _playbackState.value.activeMessageId == messageId) {
            stop()
        } else {
            playBase64(context, messageId, base64Audio, onFinished)
        }
    }

    /** Toggle play/stop for a streamed (multi-chunk) message. */
    fun togglePlayChunks(context: Context, messageId: String, chunks: List<String>) {
        if (_playbackState.value.isPlaying && _playbackState.value.activeMessageId == messageId) {
            stop()
        } else {
            playChunks(context, messageId, chunks)
        }
    }
}
