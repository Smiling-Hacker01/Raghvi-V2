package com.raghvi.assistant.voice

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioManager
import android.media.AudioRecordingConfiguration
import android.media.ToneGenerator
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.raghvi.assistant.MainActivity
import com.raghvi.assistant.R
import com.raghvi.assistant.actions.ActionDispatcher
import com.raghvi.assistant.actions.ClockActions
import com.raghvi.assistant.actions.WhatsAppActions
import com.raghvi.assistant.network.ActionProposalPayload
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.LiveGeminiVoiceRequest
import com.raghvi.assistant.voice.wake.PorcupineWakeWordEngine
import com.raghvi.assistant.voice.wake.WakeEvent
import com.raghvi.assistant.voice.wake.WakeSession
import com.raghvi.assistant.voice.wake.WakeState
import com.raghvi.assistant.voice.wake.WakeWord
import com.raghvi.assistant.voice.wake.WakeWordEngine
import com.raghvi.assistant.voice.wake.WakeWordSetup
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Hands-free "Hey Raghvi": a microphone foreground service driven by [WakeSession].
 *
 * - Listening: Porcupine reads the mic on-device and takes no audio focus, so YouTube,
 *   Spotify and calls carry on untouched.
 * - On the wake word: the engine lets go of the mic, a short tone plays, other media is
 *   ducked and one speech-recognition session captures the command.
 * - The command goes to /chat/live-gemini-voice; the reply plays while the mic stays closed,
 *   then listening resumes.
 *
 * All events go through [send] onto the main thread, so state changes never overlap.
 */
class RaghviVoiceDaemonService : Service() {

    private val handler = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    private var state: WakeState = WakeState.Off
    private var engine: WakeWordEngine? = null
    private var recognizer: VoiceInputManager? = null
    private var recordingCallback: AudioManager.AudioRecordingCallback? = null
    private var reply: List<Utterance> = emptyList()
    private val timeouts = mutableListOf<Runnable>()
    private var failuresInARow = 0
    private val resetFailures = Runnable { failuresInARow = 0 }

    /** One thing to say: cloned-voice audio from the server, or text for on-device speech. */
    private sealed interface Utterance {
        data class Audio(val base64: String) : Utterance
        data class Text(val text: String) : Utterance
    }

    companion object {
        private const val TAG = "RaghviVoiceDaemon"
        private const val NOTIFICATION_ID = 2026
        private const val CHANNEL_ID = "raghvi_voice_daemon_channel"
        private const val SENSITIVITY = 0.6f
        private const val CAPTURE_TIMEOUT_MS = 15_000L
        private const val SPEAKING_TIMEOUT_MS = 120_000L
        private const val STABLE_LISTENING_MS = 60_000L

        const val ACTION_START_LISTENING = "com.raghvi.assistant.START_BACKGROUND_LISTENING"
        const val ACTION_STOP_LISTENING = "com.raghvi.assistant.STOP_BACKGROUND_LISTENING"
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()

        val setup = WakeWord.setup(this)
        val problem = when {
            setup is WakeWordSetup.Missing -> setup.reason
            !WakeWord.hasMicPermission(this) -> "microphone permission is off"
            else -> null
        }
        if (problem != null) {
            giveUp(problem)
            return
        }
        try {
            // A microphone foreground service may only start while the app is in use;
            // Android 14+ throws otherwise, so this is caught rather than crashing.
            ServiceCompat.startForeground(
                this,
                NOTIFICATION_ID,
                buildNotification(WakeSession.describe(WakeState.Listening)),
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0
            )
        } catch (e: Exception) {
            Log.e(TAG, "Unable to start the microphone foreground service", e)
            giveUp("Android didn't allow listening to start; open Raghvi and turn it on again")
            return
        }

        engine = PorcupineWakeWordEngine(
            context = this,
            setup = setup as WakeWordSetup.Ready,
            sensitivity = SENSITIVITY,
            onWake = {
                // Raghvi's own voice (a reply in the chat screen) says her name; don't wake on it.
                if (AudioPlayer.playbackState.value.isPlaying || RaghviTts.isSpeaking) {
                    Log.i(TAG, "Wake word ignored: Raghvi is speaking")
                } else {
                    send(WakeEvent.WakeHeard)
                }
            },
            onFailure = { failure ->
                handler.post {
                    handler.removeCallbacks(resetFailures)
                    failuresInARow++
                    dispatch(WakeEvent.EngineFailed(failure.reason, failure.permanent, failuresInARow))
                }
            }
        )
        watchForMicConflicts()
        send(WakeEvent.Start)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP_LISTENING) {
            // "Turn off" on the notification switches hands-free off, so it stays off.
            WakeWord.setEnabled(this, false)
            send(WakeEvent.Stop)
            return START_NOT_STICKY
        }
        return START_STICKY
    }

    private fun send(event: WakeEvent) {
        handler.post { dispatch(event) }
    }

    private fun dispatch(event: WakeEvent) {
        val old = state
        val new = WakeSession.next(old, event)
        if (new == old) return
        state = new
        Log.i(TAG, "$old -> $new on $event")
        WakeWord.publish(new)
        clearTimeouts()

        // The engine reads the mic only in the listening states.
        if (WakeSession.engineRuns(new) && !WakeSession.engineRuns(old)) engine?.start()
        if (!WakeSession.engineRuns(new) && WakeSession.engineRuns(old)) engine?.stop()

        when (new) {
            WakeState.Listening -> {
                ReplyAudioFocus.release()
                // Listening that holds for a minute means the engine recovered.
                handler.removeCallbacks(resetFailures)
                handler.postDelayed(resetFailures, STABLE_LISTENING_MS)
            }
            WakeState.Capturing -> captureCommand()
            WakeState.Processing -> process((event as WakeEvent.CommandHeard).text)
            WakeState.Speaking -> speak()
            is WakeState.Retrying -> {
                engine?.release()
                after(new.retryInMs) { send(WakeEvent.Start) }
            }
            is WakeState.Unavailable -> {
                giveUp(new.reason)
                return
            }
            WakeState.Off -> {
                stopSelf()
                return
            }
            WakeState.MicBusy -> Unit
        }
        updateNotification(WakeSession.describe(new))
    }

    // --- capturing the command -----------------------------------------------------------

    private fun captureCommand() {
        // Duck other media while the user speaks. If the system refuses (e.g. a call is
        // active), don't capture at all.
        if (!ReplyAudioFocus.acquire(this) { send(WakeEvent.NothingHeard) }) {
            send(WakeEvent.NothingHeard)
            return
        }
        playWakeTone()
        val input = recognizer ?: VoiceInputManager(this).also { recognizer = it }
        input.isContinuous = false
        input.onResultListener = { _, _, command -> send(WakeEvent.CommandHeard(command)) }
        input.onErrorListener = { code ->
            Log.i(TAG, "No command captured (recognizer error $code)")
            send(WakeEvent.NothingHeard)
        }
        // Give the engine a moment to release the mic and the tone to finish.
        after(250) { if (state == WakeState.Capturing) input.startListening("hi-IN") }
        after(CAPTURE_TIMEOUT_MS) {
            input.stopListening()
            send(WakeEvent.NothingHeard)
        }
    }

    private fun playWakeTone() {
        runCatching {
            val tone = ToneGenerator(AudioManager.STREAM_NOTIFICATION, 70)
            tone.startTone(ToneGenerator.TONE_PROP_ACK, 150)
            handler.postDelayed({ tone.release() }, 400)
        }.onFailure { Log.w(TAG, "Wake tone unavailable", it) }
    }

    // --- getting the reply ---------------------------------------------------------------

    private fun process(command: String) {
        scope.launch {
            reply = try {
                val response = withContext(Dispatchers.IO) {
                    ApiClient.authApi.sendLiveGeminiVoice(LiveGeminiVoiceRequest(message = command, mode = "chat"))
                }
                val spoken = mutableListOf<Utterance>(
                    response.audio_base64?.takeIf { it.isNotBlank() }?.let { Utterance.Audio(it) }
                        ?: Utterance.Text(response.assistant_message)
                )
                deliverAction(response.action_proposal)?.let { spoken += Utterance.Text(it) }
                spoken
            } catch (e: Exception) {
                Log.e(TAG, "Wake command failed", e)
                listOf(Utterance.Text("Sorry, I couldn't reach Raghvi just now. Please try again."))
            }
            send(WakeEvent.ReplyReady)
        }
    }

    /**
     * Android silently blocks activity starts from a background service, so every action is
     * offered as a notification the user taps. Returns a sentence to say if it couldn't be.
     */
    private fun deliverAction(proposal: ActionProposalPayload?): String? {
        if (proposal == null) return null
        val shown = when {
            ClockActions.handles(proposal.action_type) ->
                ClockActions.notifyToRun(this, proposal.action_type, proposal.parameters)
            proposal.action_type == "send_whatsapp_message" ->
                WhatsAppActions.parse(proposal.parameters)?.let { WhatsAppActions.notifyToConfirm(this, it) } ?: false
            else -> ActionDispatcher.notifyToRun(this, proposal.action_type, proposal.parameters)
        }
        if (shown) return null
        Log.w(TAG, "Action ${proposal.action_type} not shown: invalid or notifications blocked")
        return "I couldn't show that for you to confirm. Open the app and ask me again."
    }

    // --- speaking the reply --------------------------------------------------------------

    private fun speak() {
        // Safety net: if a player never reports back, don't stay deaf.
        after(SPEAKING_TIMEOUT_MS) {
            Log.w(TAG, "Reply playback did not finish in time")
            AudioPlayer.stop()
            send(WakeEvent.PlaybackDone)
        }
        speakFrom(0)
    }

    private fun speakFrom(index: Int) {
        if (state != WakeState.Speaking) return
        val item = reply.getOrNull(index) ?: run {
            send(WakeEvent.PlaybackDone)
            return
        }
        val next: () -> Unit = { handler.post { speakFrom(index + 1) } }
        when (item) {
            is Utterance.Audio -> AudioPlayer.playBase64(this, "bg-wake-reply", item.base64, next)
            is Utterance.Text -> RaghviTts.speak(this, item.text, next)
        }
    }

    // --- microphone conflicts ------------------------------------------------------------

    /** Another app (a call, a recorder) can silence our capture; pause instead of failing. */
    private fun watchForMicConflicts() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return
        val audioManager = getSystemService(AudioManager::class.java) ?: return
        val callback = object : AudioManager.AudioRecordingCallback() {
            override fun onRecordingConfigChanged(configs: MutableList<AudioRecordingConfiguration>) {
                val silenced = audioManager.activeRecordingConfigurations.any { it.isClientSilenced }
                send(if (silenced) WakeEvent.MicSilenced else WakeEvent.MicFree)
            }
        }
        audioManager.registerAudioRecordingCallback(callback, handler)
        recordingCallback = callback
    }

    // --- helpers -------------------------------------------------------------------------

    private fun after(delayMs: Long, action: () -> Unit) {
        val runnable = Runnable(action)
        timeouts += runnable
        handler.postDelayed(runnable, delayMs)
    }

    private fun clearTimeouts() {
        timeouts.forEach(handler::removeCallbacks)
        timeouts.clear()
    }

    /** Can't run: say why in the settings screen, then stop holding the microphone. */
    private fun giveUp(reason: String) {
        Log.w(TAG, "Wake word unavailable: $reason")
        state = WakeState.Unavailable(reason)
        WakeWord.publish(state)
        stopSelf()
    }

    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Hey Raghvi listening",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Shown while Raghvi listens for \"Hey Raghvi\" on this phone."
            setShowBadge(false)
        }
        getSystemService(NotificationManager::class.java)?.createNotificationChannel(channel)
    }

    private fun buildNotification(statusText: String): Notification {
        val openApp = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val turnOff = PendingIntent.getService(
            this,
            1,
            Intent(this, RaghviVoiceDaemonService::class.java).setAction(ACTION_STOP_LISTENING),
            PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Hey Raghvi")
            .setContentText(statusText)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(openApp)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Turn off", turnOff)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }

    private fun updateNotification(text: String) {
        getSystemService(NotificationManager::class.java)?.notify(NOTIFICATION_ID, buildNotification(text))
    }

    override fun onDestroy() {
        Log.i(TAG, "Wake-word service stopping")
        clearTimeouts()
        handler.removeCallbacksAndMessages(null)
        recordingCallback?.let { getSystemService(AudioManager::class.java)?.unregisterAudioRecordingCallback(it) }
        engine?.release()
        engine = null
        recognizer?.stopListening()
        recognizer?.destroy()
        recognizer = null
        AudioPlayer.stop()
        ReplyAudioFocus.release()
        scope.cancel()
        // Keep an "Unavailable" reason visible in settings; otherwise we're simply off.
        if (state !is WakeState.Unavailable) WakeWord.publish(WakeState.Off)
        super.onDestroy()
    }
}
