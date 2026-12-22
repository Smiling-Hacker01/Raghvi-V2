package com.raghvi.assistant.ui.chat

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.Call
import androidx.compose.material.icons.filled.CallEnd
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import com.raghvi.assistant.actions.ContactLookup
import com.raghvi.assistant.actions.PhoneActions
import com.raghvi.assistant.actions.PhoneActions.Result
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing

/**
 * The card under a reply that asked to call someone or open an app: the countdown with
 * Cancel, a choice when several contacts or apps match, a permission to allow, or what
 * really happened. Replies loaded from history have no card: they ran (or not) earlier.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PhoneActionCard(
    actionType: String,
    result: Result?,
    onCancel: () -> Unit,
    onCallNow: () -> Unit,
    onChooseContact: (ContactLookup.PhoneContact) -> Unit,
    onChooseApp: (PhoneActions.AppEntry) -> Unit,
    onRetry: () -> Unit
) {
    val shown = result ?: return
    val context = LocalContext.current
    val contactsLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) onRetry()
    }
    // Asked only after the dialer route was used once, so the first call never waits on a prompt.
    val callsLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }

    val isCall = actionType == PhoneActions.CALL
    val failed = shown is Result.Failed || shown is Result.NotInstalled
    val container = when {
        failed -> MaterialTheme.colorScheme.errorContainer
        shown is Result.Countdown -> MaterialTheme.colorScheme.primaryContainer
        else -> MaterialTheme.colorScheme.surfaceContainerHigh
    }
    val content = when {
        failed -> MaterialTheme.colorScheme.onErrorContainer
        shown is Result.Countdown -> MaterialTheme.colorScheme.onPrimaryContainer
        else -> MaterialTheme.colorScheme.onSurface
    }

    Surface(
        shape = MaterialTheme.shapes.medium,
        color = container,
        contentColor = content,
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = Spacing.xs)
            .semantics { liveRegion = LiveRegionMode.Polite }
    ) {
        Column(
            modifier = Modifier.padding(Spacing.md),
            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                when {
                    shown is Result.Working -> CircularProgressIndicator(
                        modifier = Modifier.size(Sizes.iconMd),
                        strokeWidth = Spacing.xxs
                    )
                    failed -> Icon(Icons.Default.ErrorOutline, contentDescription = null, modifier = Modifier.size(Sizes.iconMd))
                    shown is Result.Cancelled -> Icon(Icons.Default.CallEnd, contentDescription = null, modifier = Modifier.size(Sizes.iconMd))
                    else -> Icon(
                        if (isCall) Icons.Default.Call else Icons.Default.Apps,
                        contentDescription = null,
                        modifier = Modifier.size(Sizes.iconMd)
                    )
                }
                Text(
                    shown.message,
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier
                        .padding(start = Spacing.sm)
                        .weight(1f)
                )
            }

            when (shown) {
                is Result.Countdown -> {
                    Text(
                        shown.contact.number,
                        style = MaterialTheme.typography.bodySmall,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    LinearProgressIndicator(
                        progress = { shown.secondsLeft / PhoneActions.COUNTDOWN_SECONDS.toFloat() },
                        modifier = Modifier.fillMaxWidth()
                    )
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                        Button(onClick = onCancel) { Text("Cancel") }
                        OutlinedButton(onClick = onCallNow) { Text("Call now") }
                    }
                }
                is Result.ChooseContact -> Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    shown.options.forEach { option ->
                        OutlinedButton(onClick = { onChooseContact(option) }, modifier = Modifier.fillMaxWidth()) {
                            Text(
                                listOfNotNull(option.name, option.label, option.number).joinToString(" · "),
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis
                            )
                        }
                    }
                }
                is Result.ChooseApp -> Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    shown.options.forEach { option ->
                        OutlinedButton(onClick = { onChooseApp(option) }, modifier = Modifier.fillMaxWidth()) {
                            Text(option.label, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                is Result.NeedsContacts -> FilledTonalButton(
                    onClick = { contactsLauncher.launch(Manifest.permission.READ_CONTACTS) }
                ) { Text("Allow contacts") }
                is Result.NotInstalled -> FilledTonalButton(
                    onClick = { PhoneActions.openStore(context, shown.appName) }
                ) { Text("Find in Play Store") }
                is Result.Done -> if (shown.askDirectCalls && !PhoneActions.hasCallPermission(context)) {
                    TextButton(onClick = { callsLauncher.launch(Manifest.permission.CALL_PHONE) }) {
                        Text("Let Raghvi call directly next time")
                    }
                }
                is Result.Failed -> TextButton(onClick = onRetry) { Text("Try again") }
                else -> Unit
            }
        }
    }
}
