package com.raghvi.assistant.voice.wake

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import androidx.core.content.ContextCompat
import com.raghvi.assistant.BuildConfig
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.voice.RaghviVoiceDaemonService
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Entry point for the hands-free wake word: the user's on/off choice (stored on this phone,
 * since listening is a property of the device), this build's setup, and the live state the
 * background service publishes for the settings screen.
 */
object WakeWord {
    private const val TAG = "WakeWord"
    private const val PREFS = "raghvi_wake_word"
    private const val KEY_ENABLED = "enabled"

    private val _state = MutableStateFlow<WakeState>(WakeState.Off)
    val state: StateFlow<WakeState> = _state.asStateFlow()

    internal fun publish(state: WakeState) {
        _state.value = state
    }

    fun isEnabled(context: Context): Boolean =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY_ENABLED, false)

    fun setEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(KEY_ENABLED, enabled).apply()
    }

    fun setup(context: Context): WakeWordSetup {
        val files = runCatching { context.assets.list(KEYWORD_ASSET_DIR)?.toList() }.getOrNull().orEmpty()
        return wakeWordSetup(BuildConfig.PICOVOICE_ACCESS_KEY, files)
    }

    fun hasMicPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    /**
     * Starts the listening service if the user turned it on and it can run. Call only while
     * the app is in the foreground: Android doesn't let a microphone service start from the
     * background (including after a reboot). Returns why it couldn't start, or null.
     */
    fun startIfEnabled(context: Context): String? {
        if (!isEnabled(context)) return null
        val setup = setup(context)
        val reason = when {
            !ApiClient.tokens().hasRefreshToken() -> "sign in to Raghvi first"
            setup is WakeWordSetup.Missing -> setup.reason
            !hasMicPermission(context) -> "microphone permission is off"
            else -> null
        }
        if (reason != null) {
            publish(WakeState.Unavailable(reason))
            return reason
        }
        return try {
            ContextCompat.startForegroundService(
                context,
                Intent(context, RaghviVoiceDaemonService::class.java)
                    .setAction(RaghviVoiceDaemonService.ACTION_START_LISTENING)
            )
            null
        } catch (e: Exception) {
            Log.e(TAG, "Couldn't start the wake-word service", e)
            val why = "Android didn't allow it to start (${e.javaClass.simpleName})"
            publish(WakeState.Unavailable(why))
            why
        }
    }

    fun stop(context: Context) {
        context.stopService(Intent(context, RaghviVoiceDaemonService::class.java))
        publish(WakeState.Off)
    }
}
