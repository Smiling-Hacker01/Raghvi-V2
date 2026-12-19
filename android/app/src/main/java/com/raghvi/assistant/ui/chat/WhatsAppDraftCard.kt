package com.raghvi.assistant.ui.chat

import com.raghvi.assistant.ui.theme.RaghviTheme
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
import androidx.compose.material3.Card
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
    onSend: () -> Unit
) {
    val context = LocalContext.current
    val request = WhatsAppActions.parse(action.parameters)
    val listenerOn = NotificationManagerCompat.getEnabledListenerPackages(context)
        .contains(context.packageName)

    Card(
        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = androidx.compose.foundation.BorderStroke(1.dp, RaghviTheme.colors.success.copy(alpha = 0.5f))
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    Icons.AutoMirrored.Filled.Chat,
                    contentDescription = null,
                    tint = RaghviTheme.colors.success,
                    modifier = Modifier.size(20.dp)
                )
                Spacer(Modifier.width(6.dp))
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
            Spacer(Modifier.height(4.dp))
            Text("To: ${request.contact}", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
            Text(
                "\"${request.message}\"",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(Modifier.height(10.dp))

            when (result) {
                null, is WhatsAppActions.Result.Failed -> {
                    result?.let {
                        Text(it.message, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                        Spacer(Modifier.height(6.dp))
                    }
                    Button(
                        onClick = onSend,
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = RaghviTheme.colors.success, contentColor = RaghviTheme.colors.onSuccess)
                    ) { Text(if (result == null) "Send" else "Try again") }
                }
                WhatsAppActions.Result.Sending -> Text(result.message, style = MaterialTheme.typography.bodySmall)
                else -> Text(
                    (if (result is WhatsAppActions.Result.Sent) "✓ " else "") + result.message,
                    style = MaterialTheme.typography.bodySmall,
                    color = if (result is WhatsAppActions.Result.Sent) RaghviTheme.colors.success else MaterialTheme.colorScheme.onSurfaceVariant
                )
            }

            if (!listenerOn && result == null) {
                Spacer(Modifier.height(6.dp))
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
