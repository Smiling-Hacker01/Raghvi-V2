package com.raghvi.assistant.ui.chat

import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Event
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.raghvi.assistant.network.ActionProposalPayload
import com.raghvi.assistant.network.ActionProposalResponse
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * Changes to an existing Google Calendar event (move, cancel, add or remove people).
 * Nothing changes until the user confirms; the card then shows what Google actually did,
 * as reported by the backend.
 */
object CalendarChange {
    private val TYPES = setOf("reschedule_meeting", "cancel_meeting", "update_meeting_attendees")

    fun handles(actionType: String?): Boolean = actionType in TYPES

    data class Summary(
        val heading: String,
        val title: String,
        val lines: List<String>,
        val confirmLabel: String,
        val destructive: Boolean
    )

    private fun JsonObject.emails(key: String): List<String> =
        (this[key] as? JsonArray)
            ?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
            ?.filter { it.isNotBlank() }
            .orEmpty()

    fun summarize(actionType: String, params: JsonObject): Summary {
        val title = params.stringParam("title") ?: "Event"
        val now = params.stringParam("when")
        return when (actionType) {
            "reschedule_meeting" -> Summary(
                heading = "Move event",
                title = title,
                lines = listOfNotNull(
                    now?.let { "From: $it" },
                    params.stringParam("new_when")?.let { "To: $it" }
                ),
                confirmLabel = "Confirm move",
                destructive = false
            )
            "cancel_meeting" -> Summary(
                heading = "Cancel event",
                title = title,
                lines = listOfNotNull(now, "Google will tell the people invited."),
                confirmLabel = "Cancel this event",
                destructive = true
            )
            else -> Summary(
                heading = "Change people",
                title = title,
                lines = listOfNotNull(
                    now,
                    params.emails("add").takeIf { it.isNotEmpty() }
                        ?.let { "Invite: ${it.joinToString(", ")}" },
                    params.emails("remove").takeIf { it.isNotEmpty() }
                        ?.let { "Remove: ${it.joinToString(", ")}" }
                ),
                confirmLabel = "Confirm change",
                destructive = false
            )
        }
    }

    private fun failure(params: JsonObject) =
        "Couldn't change it: ${params.stringParam("error") ?: "unknown error"}."

    /** State for a proposal as it arrived in the chat, before this screen confirmed it. */
    fun initialState(status: String?, params: JsonObject): MeetingCardState = when (status) {
        "executed" -> MeetingCardState.Finished(true, "Done.", null, null)
        "failed" -> MeetingCardState.Finished(false, failure(params), null, null)
        "cancelled" -> MeetingCardState.Finished(false, "Not changed.", null, null)
        "expired" -> MeetingCardState.Finished(false, "This expired. Ask me again.", null, null)
        else -> MeetingCardState.AwaitingConfirmation
    }

    /** State after the backend answered a confirmation: its outcome, never our guess. */
    fun resultState(response: ActionProposalResponse): MeetingCardState.Finished {
        val succeeded = response.status == "executed"
        val fallback = if (succeeded) "Done." else failure(response.parameters)
        return MeetingCardState.Finished(succeeded, response.outcome ?: fallback, null, null)
    }
}

@Composable
fun CalendarChangeContent(
    action: ActionProposalPayload,
    state: MeetingCardState?,
    onConfirm: (String) -> Unit
) {
    val summary = CalendarChange.summarize(action.action_type, action.parameters)
    val proposalId = action.proposal_id ?: action.id
    val current = state ?: CalendarChange.initialState(action.status, action.parameters)

    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(
            imageVector = Icons.Default.Event,
            contentDescription = null,
            tint = MaterialTheme.colorScheme.primary,
            modifier = Modifier.size(Sizes.iconMd)
        )
        Spacer(modifier = Modifier.width(Spacing.sm))
        Text(
            summary.heading,
            style = MaterialTheme.typography.labelLarge,
            color = MaterialTheme.colorScheme.primary,
            fontWeight = FontWeight.Bold
        )
    }
    Spacer(modifier = Modifier.height(Spacing.sm))
    Text(summary.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
    summary.lines.forEach { line ->
        Text(
            line,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
    Spacer(modifier = Modifier.height(Spacing.md))

    when (current) {
        MeetingCardState.AwaitingConfirmation, MeetingCardState.Sending -> Column {
            val busy = current == MeetingCardState.Sending
            Text(
                "Nothing has changed yet.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(modifier = Modifier.height(Spacing.sm))
            Button(
                onClick = { proposalId?.let(onConfirm) },
                enabled = !busy && proposalId != null,
                colors = if (summary.destructive) {
                    ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                } else {
                    ButtonDefaults.buttonColors()
                },
                modifier = Modifier.fillMaxWidth()
            ) {
                if (busy) {
                    CircularProgressIndicator(modifier = Modifier.size(Sizes.iconSm), strokeWidth = Spacing.xxs)
                    Spacer(modifier = Modifier.width(Spacing.sm))
                    Text("Updating…", style = MaterialTheme.typography.labelMedium)
                } else {
                    Text(summary.confirmLabel, style = MaterialTheme.typography.labelMedium)
                }
            }
        }

        is MeetingCardState.Finished -> Text(
            current.message,
            style = MaterialTheme.typography.bodySmall,
            color = if (current.succeeded) MaterialTheme.colorScheme.onSurface
            else MaterialTheme.colorScheme.error
        )
    }
}
