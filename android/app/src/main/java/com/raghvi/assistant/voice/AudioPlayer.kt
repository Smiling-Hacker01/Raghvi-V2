package com.raghvi.assistant.voice

import android.content.Context
import android.media.AudioAttributes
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

object AudioPlayer {
    private const val TAG = "RaghviAudioPlayer"
    private var mediaPlayer: MediaPlayer? = null
    private var currentTempFile: File? = null
    private var onCompletionCallback: (() -> Unit)? = null

    // Main-thread handler serializes all queue + MediaPlayer operations so the
    // SSE-collecting coroutine and MediaPlayer callbacks never race.
    private val mainHandler = Handler(Looper.getMainLooper())

    // Sequential playback queue (used for live streaming and for replaying a
    // streamed message's sentences one after another, gaplessly).
    private val queue = ArrayDeque<ByteArray>()
    private var queueActive = false
    private var queuePlaying = false
    private var queueMessageId: String? = null
    private var queueContext: Context? = null
    private var queueOnFinished: (() -> Unit)? = null

    private val _playbackState = MutableStateFlow(AudioPlaybackState())
    val playbackState: StateFlow<AudioPlaybackState> = _playbackState.asStateFlow()

    /**
     * Decodes Base64 audio string, caches it locally, and streams playback.
     */
    fun playBase64(
        context: Context,
        messageId: String,
        base64Audio: String,
        onFinished: () -> Unit = {}
    ) {
        stop()

        try {
            val audioBytes = Base64.decode(base64Audio, Base64.DEFAULT)
            if (audioBytes == null || audioBytes.isEmpty()) {
                _playbackState.update {
                    it.copy(isPlaying = false, errorMessage = "Empty audio payload")
                }
                return
            }

            // Create temporary cache file
            val tempFile = File.createTempFile("raghvi_voice_", ".wav", context.cacheDir)
            FileOutputStream(tempFile).use { fos ->
                fos.write(audioBytes)
                fos.flush()
            }
            currentTempFile = tempFile
            onCompletionCallback = onFinished

            val player = MediaPlayer().apply {
                setAudioAttributes(
                    AudioAttributes.Builder()
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
                        .build()
                )
                setDataSource(tempFile.absolutePath)
                setOnPreparedListener { mp ->
                    mp.start()
                    _playbackState.update {
                        it.copy(
                            isPlaying = true,
                            activeMessageId = messageId,
                            errorMessage = null
                        )
                    }
                }
                setOnCompletionListener {
                    stop()
                    onCompletionCallback?.invoke()
                }
                setOnErrorListener { _, what, extra ->
                    Log.e(TAG, "MediaPlayer error: what=$what extra=$extra")
                    stop()
                    _playbackState.update {
                        it.copy(
                            isPlaying = false,
                            errorMessage = "Audio playback failed (code $what)"
                        )
                    }
                    true
                }
                prepareAsync()
            }
            mediaPlayer = player

        } catch (e: Exception) {
            Log.e(TAG, "Failed to initialize audio playback", e)
            _playbackState.update {
                it.copy(
                    isPlaying = false,
                    errorMessage = "We couldn't play that voice message."
                )
            }
        }
    }

    // ------------------------------------------------------------------
    // Sequential queue playback (live streaming + streamed-message replay)
    // ------------------------------------------------------------------

    /** Begin a new sequential playback session for [messageId]; clears any prior audio. */
    fun beginStream(context: Context, messageId: String, onFinished: () -> Unit = {}) {
        mainHandler.post {
            stopInternal()
            queue.clear()
            queueActive = true
            queuePlaying = false
            queueMessageId = messageId
            queueContext = context.applicationContext
            queueOnFinished = onFinished
            _playbackState.update {
                it.copy(isPlaying = true, activeMessageId = messageId, errorMessage = null)
            }
        }
    }

    /** Add one Base64 audio clip to the current session; starts playback if idle. */
    fun enqueueStream(base64Audio: String?) {
        if (base64Audio.isNullOrBlank()) return
        mainHandler.post {
            if (!queueActive) return@post
            val bytes = try {
                Base64.decode(base64Audio, Base64.DEFAULT)
            } catch (e: Exception) {
                Log.w(TAG, "Failed to decode streamed audio chunk", e)
                null
            }
            if (bytes == null || bytes.isEmpty()) return@post
            queue.addLast(bytes)
            if (!queuePlaying) playNextInQueue()
        }
    }

    /** Signal that no more clips will arrive; finishes once the queue drains. */
    fun endStream() {
        mainHandler.post {
            queueActive = false
            if (!queuePlaying && queue.isEmpty()) finishQueue()
        }
    }

    /** Replay a streamed message's sentences in order. */
    fun playChunks(context: Context, messageId: String, chunks: List<String>) {
        beginStream(context, messageId)
        chunks.forEach { enqueueStream(it) }
        endStream()
    }

    private fun playNextInQueue() {
        val ctx = queueContext
        val bytes = queue.removeFirstOrNull()
        if (bytes == null || ctx == null) {
            if (!queueActive) finishQueue() else queuePlaying = false
            return
        }
        queuePlaying = true
        try {
            val tempFile = File.createTempFile("raghvi_stream_", ".wav", ctx.cacheDir)
            FileOutputStream(tempFile).use { it.write(bytes); it.flush() }
            currentTempFile = tempFile

            val player = MediaPlayer().apply {
                setAudioAttributes(
                    AudioAttributes.Builder()
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
                        .build()
                )
                setDataSource(tempFile.absolutePath)
                setOnPreparedListener { it.start() }
                setOnCompletionListener {
                    releaseCurrentPlayer()
                    mainHandler.post { playNextInQueue() }
                }
                setOnErrorListener { _, what, extra ->
                    Log.e(TAG, "Stream MediaPlayer error: what=$what extra=$extra")
                    releaseCurrentPlayer()
                    mainHandler.post { playNextInQueue() }
                    true
                }
                prepareAsync()
            }
            mediaPlayer = player
        } catch (e: Exception) {
            Log.e(TAG, "Failed to play queued audio chunk", e)
            releaseCurrentPlayer()
            mainHandler.post { playNextInQueue() }
        }
    }

    private fun finishQueue() {
        queuePlaying = false
        queueActive = false
        queueMessageId = null
        queueContext = null
        _playbackState.update { it.copy(isPlaying = false, activeMessageId = null) }
        queueOnFinished?.invoke()
        queueOnFinished = null
    }

    private fun releaseCurrentPlayer() {
        try {
            mediaPlayer?.let {
                if (it.isPlaying) it.stop()
                it.reset()
                it.release()
            }
        } catch (e: Exception) {
            Log.w(TAG, "Exception releasing stream player", e)
        } finally {
            mediaPlayer = null
        }
        try {
            currentTempFile?.delete()
        } catch (_: Exception) {}
        currentTempFile = null
    }

    /**
     * Stops audio playback and clears temp resources (including any active queue).
     */
    fun stop() {
        mainHandler.post { stopInternal() }
    }

    private fun stopInternal() {
        queue.clear()
        queueActive = false
        queuePlaying = false
        queueMessageId = null
        queueContext = null
        queueOnFinished = null
        releaseCurrentPlayer()
        _playbackState.update {
            it.copy(isPlaying = false, activeMessageId = null)
        }
    }

    /**
     * Toggle play/pause for a specific message.
     */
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
