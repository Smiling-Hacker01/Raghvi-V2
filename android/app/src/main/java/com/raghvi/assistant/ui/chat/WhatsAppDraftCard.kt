package com.raghvi.assistant.ui.chat

import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import com.raghvi.assistant.ui.theme.RaghviTheme
import android.Manifest
import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Chat
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.Card
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationManagerCompat
import com.raghvi.assistant.actions.ContactLookup
import com.raghvi.assistant.actions.WhatsAppActions
import com.raghvi.assistant.network.ActionProposalPayload


/**
 * A WhatsApp message drafted from the user's own words. Nothing is sent until they tap
 * Send, and the result shown is what WhatsApp actually did.
 */
@Composable
fun WhatsAppDraftCard(
    action: ActionProposalPayload,
    result: WhatsAppActions.Result?,
    onSend: () -> Unit,
    onChooseContact: (ContactLookup.PhoneContact?) -> Unit = {}
) {
    val context = LocalContext.current
    val request = WhatsAppActions.parse(action.parameters)
    // Contacts are asked for only when a name has to be matched to a number; either way
    // the send goes ahead (without them, WhatsApp opens for the user to pick the chat).
    val contactsLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        onSend()
    }
    val sendTapped = {
        val needs = request != null &&
            WhatsAppActions.needsContact(request, WhatsAppActions.hasLiveReply(request)) &&
            !ContactLookup.hasPermission(context)
        if (needs) contactsLauncher.launch(Manifest.permission.READ_CONTACTS) else onSend()
    }
    val listenerOn = NotificationManagerCompat.getEnabledListenerPackages(context)
        .contains(context.packageName)

    Card(
        modifier = Modifier.fillMaxWidth().padding(top = Spacing.sm),
        shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = androidx.compose.foundation.BorderStroke(Sizes.hairline, RaghviTheme.colors.success.copy(alpha = 0.5f))
    ) {
        Column(modifier = Modifier.padding(Spacing.lg)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    Icons.AutoMirrored.Filled.Chat,
                    contentDescription = null,
                    tint = RaghviTheme.colors.success,
                    modifier = Modifier.size(Sizes.iconMd)
                )
                Spacer(Modifier.width(Spacing.sm))
                Text(
                    "WhatsApp message — not sent yet",
                    style = MaterialTheme.typography.labelLarge,
                    fontWeight = FontWeight.Bold
                )
            }
            if (request == null) {
                Text(
                    "This draft is missing a recipient or message.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error
                )
                return@Column
            }
            Spacer(Modifier.height(Spacing.xs))
            Text("To: ${request.contact}", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
            Text(
                "\"${request.message}\"",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(Modifier.height(Spacing.md))

            when (result) {
                null, is WhatsAppActions.Result.Failed -> {
                    result?.let {
                        Text(it.message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                        Spacer(Modifier.height(Spacing.sm))
                    }
                    Button(
                        onClick = sendTapped,
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = RaghviTheme.colors.success, contentColor = RaghviTheme.colors.onSuccess)
                    ) { Text(if (result == null) "Send" else "Try again") }
                }
                WhatsAppActions.Result.Sending -> Text(result.message, style = MaterialTheme.typography.bodySmall)
                is WhatsAppActions.Result.ChooseContact -> ContactChooser(result, onChooseContact)
                else -> {
                    Text(
                        (if (result is WhatsAppActions.Result.Sent) "✓ " else "") + result.message,
                        style = MaterialTheme.typography.bodySmall,
                        color = if (result is WhatsAppActions.Result.Sent) RaghviTheme.colors.success else MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    // The card stays usable: WhatsApp may have been closed before Send, or
                    // the user wants the same words to go again.
                    Spacer(Modifier.height(Spacing.xs))
                    OutlinedButton(onClick = sendTapped, modifier = Modifier.fillMaxWidth()) {
                        Text(if (result is WhatsAppActions.Result.NeedsYourTap) "Open WhatsApp again" else "Send again")
                    }
                }
            }

            if (!listenerOn && result == null) {
                Spacer(Modifier.height(Spacing.sm))
                Text(
                    "Notification access is off, so I'll open WhatsApp for you to send it. " +
                        "Turn it on to let me reply in chats that have a notification showing.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                TextButton(onClick = {
                    runCatching {
                        context.startActivity(
                            Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        )
                    }
                }) { Text("Turn on notification access") }
            }
        }
    }
}

/** Several contacts share the name: one button per number, plus "pick in WhatsApp". */
@Composable
private fun ContactChooser(
    result: WhatsAppActions.Result.ChooseContact,
    onChoose: (ContactLookup.PhoneContact?) -> Unit
) {
    Text(result.message, style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
    Spacer(Modifier.height(Spacing.sm))
    Column(verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(Spacing.xs)) {
        result.options.forEach { contact ->
            OutlinedButton(onClick = { onChoose(contact) }, modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    Text(contact.name, style = MaterialTheme.typography.bodyMedium)
                    Text(
                        listOfNotNull(contact.label, contact.number).joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
        }
        TextButton(onClick = { onChoose(null) }) { Text("None of these — pick in WhatsApp") }
    }
}
