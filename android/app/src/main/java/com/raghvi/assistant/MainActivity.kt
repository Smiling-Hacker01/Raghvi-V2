package com.raghvi.assistant

import android.content.Intent
import android.os.Bundle
import android.os.Process
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import com.raghvi.assistant.navigation.RaghviNavGraph
import com.raghvi.assistant.ui.theme.RaghviAIAssistantTheme
import kotlin.system.exitProcess

class MainActivity : ComponentActivity() {
    override fun onStart() {
        super.onStart()
        // The app is in the foreground now, the only time Android lets a microphone service
        // start: bring "Hey Raghvi" back if the user had it on.
        com.raghvi.assistant.voice.wake.WakeWord.startIfEnabled(this)
        androidx.core.app.NotificationManagerCompat.from(this)
            .cancel(com.raghvi.assistant.voice.wake.WakeWordBootReceiver.NOTIFICATION_ID)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        installCrashReporter()

        val crashTrace = intent.getStringExtra(EXTRA_CRASH_TRACE)
        if (crashTrace != null) {
            setContent { CrashScreen(crashTrace) }
            return
        }

        enableEdgeToEdge()
        setContent {
            RaghviAIAssistantTheme {
                Scaffold(modifier = Modifier.fillMaxSize()) { innerPadding ->
                    // Mark the system-bar insets as consumed here, so nested Scaffolds,
                    // TopAppBars and imePadding() don't apply them a second time.
                    RaghviNavGraph(
                        modifier = Modifier
                            .padding(innerPadding)
                            .consumeWindowInsets(innerPadding)
                    )
                }
            }
        }
    }

    /**
     * On an otherwise-fatal crash, relaunch into a screen that shows the stack trace so
     * it can be read/screenshotted without a USB connection, and also save it to the
     * app's external files dir (Android/data/<pkg>/files/last_crash.txt).
     */
    private fun installCrashReporter() {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            val trace = Log.getStackTraceString(throwable)
            runCatching { getExternalFilesDir(null)?.let { java.io.File(it, "last_crash.txt").writeText(trace) } }
            runCatching {
                val restart = Intent(this, MainActivity::class.java).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
                    putExtra(EXTRA_CRASH_TRACE, trace)
                }
                startActivity(restart)
            }.onFailure { previous?.uncaughtException(thread, throwable) }
            Process.killProcess(Process.myPid())
            exitProcess(1)
        }
    }

    companion object {
        private const val EXTRA_CRASH_TRACE = "crash_trace"
    }
}

@androidx.compose.runtime.Composable
private fun CrashScreen(trace: String) {
    RaghviAIAssistantTheme {
        Scaffold(modifier = Modifier.fillMaxSize()) { padding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(padding)
                    .padding(16.dp)
                    .verticalScroll(rememberScrollState())
            ) {
                Text("Something went wrong", style = MaterialTheme.typography.titleLarge)
                Text(
                    "Please screenshot this and share it so it can be fixed:",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(vertical = 8.dp)
                )
                Text(
                    text = trace,
                    style = MaterialTheme.typography.bodySmall,
                    fontFamily = FontFamily.Monospace,
                    color = MaterialTheme.colorScheme.error
                )
            }
        }
    }
}
