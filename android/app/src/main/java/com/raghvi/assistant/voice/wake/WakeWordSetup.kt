package com.raghvi.assistant.voice.wake

/**
 * Whether this build can run the wake word. Porcupine needs a Picovoice AccessKey (from
 * local.properties or the PICOVOICE_ACCESS_KEY environment variable at build time, never
 * committed) and at least one Android keyword file (.ppn) in assets/wakeword/.
 */
sealed interface WakeWordSetup {
    data class Ready(val accessKey: String, val keywordAssets: List<String>) : WakeWordSetup
    data class Missing(val reason: String) : WakeWordSetup
}

const val KEYWORD_ASSET_DIR = "wakeword"

fun wakeWordSetup(accessKey: String, assetFiles: List<String>): WakeWordSetup {
    val keywords = assetFiles
        .filter { it.endsWith(".ppn", ignoreCase = true) }
        .sorted()
        .map { "$KEYWORD_ASSET_DIR/$it" }
    return when {
        accessKey.isBlank() -> WakeWordSetup.Missing("this build has no Picovoice AccessKey")
        keywords.isEmpty() -> WakeWordSetup.Missing("this build has no \"Hey Raghvi\" keyword file")
        else -> WakeWordSetup.Ready(accessKey.trim(), keywords)
    }
}
