package com.raghvi.assistant.voice.wake

import android.content.Context
import android.util.Log
import ai.picovoice.porcupine.PorcupineActivationLimitException
import ai.picovoice.porcupine.PorcupineActivationRefusedException
import ai.picovoice.porcupine.PorcupineException
import ai.picovoice.porcupine.PorcupineIOException
import ai.picovoice.porcupine.PorcupineInvalidArgumentException
import ai.picovoice.porcupine.PorcupineKeyException
import ai.picovoice.porcupine.PorcupineManager

/** Listens for the wake word on-device. Reads raw microphone frames; never takes audio focus. */
interface WakeWordEngine {
    /** Starts listening. Failures are reported through [onFailure], never thrown. */
    fun start()
    fun stop()
    fun release()
}

/** Why the engine failed, and whether retrying could help. */
data class EngineFailure(val reason: String, val permanent: Boolean)

/** Porcupine errors that a retry cannot fix (bad key, plan limits, a broken keyword file). */
fun classifyPorcupineError(e: PorcupineException): EngineFailure = when (e) {
    is PorcupineKeyException, is PorcupineActivationRefusedException ->
        EngineFailure("Picovoice did not accept the AccessKey", permanent = true)
    is PorcupineActivationLimitException ->
        EngineFailure("the Picovoice AccessKey has reached its device limit", permanent = true)
    is PorcupineIOException, is PorcupineInvalidArgumentException ->
        EngineFailure("the keyword file doesn't work with this app version", permanent = true)
    else -> EngineFailure("the wake-word engine stopped (${e.javaClass.simpleName})", permanent = false)
}

class PorcupineWakeWordEngine(
    private val context: Context,
    private val setup: WakeWordSetup.Ready,
    private val sensitivity: Float,
    private val onWake: () -> Unit,
    private val onFailure: (EngineFailure) -> Unit
) : WakeWordEngine {
    private var manager: PorcupineManager? = null

    override fun start() {
        try {
            val porcupine = manager ?: PorcupineManager.Builder()
                .setAccessKey(setup.accessKey)
                .setKeywordPaths(setup.keywordAssets.toTypedArray())
                .setSensitivities(FloatArray(setup.keywordAssets.size) { sensitivity })
                .setErrorCallback { error ->
                    Log.e(TAG, "Porcupine runtime error", error)
                    onFailure(classifyPorcupineError(error))
                }
                .build(context.applicationContext) { _ -> onWake() }
                .also { manager = it }
            porcupine.start()
        } catch (e: PorcupineException) {
            Log.e(TAG, "Porcupine failed to start", e)
            release()
            onFailure(classifyPorcupineError(e))
        }
    }

    override fun stop() {
        try {
            manager?.stop()
        } catch (e: PorcupineException) {
            Log.w(TAG, "Porcupine failed to stop cleanly", e)
        }
    }

    override fun release() {
        stop()
        manager?.delete()
        manager = null
    }

    private companion object {
        const val TAG = "PorcupineWakeWord"
    }
}
