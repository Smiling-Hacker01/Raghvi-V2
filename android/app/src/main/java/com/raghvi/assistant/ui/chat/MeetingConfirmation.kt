package com.raghvi.assistant.ui.chat

import com.raghvi.assistant.network.ActionProposalResponse
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull

/**
 * What the meeting card shows. Invitations are only sent by the backend when the user
 * confirms, and the card reports exactly what the backend says happened.
 */
sealed interface MeetingCardState {
    /** Proposed, not sent. */
    data object AwaitingConfirmation : MeetingCardState

    data object Sending : MeetingCardState

    data class Finished(
        val succeeded: Boolean,
        val message: String,
        /** Only ever a link Google Calendar returned, never one made up on our side. */
        val meetLink: String?,
        val eventLink: String?
    ) : MeetingCardState
}

/** A string parameter, treating JSON null and blanks as absent. */
internal fun JsonObject.stringParam(key: String): String? =
    (this[key] as? JsonPrimitive)?.takeIf { it.isString }?.content?.takeIf { it.isNotBlank() }

/**
 * The meeting link is trustworthy only when Google Calendar created the event. Older
 * proposals carried a locally generated link that leads to no meeting at all.
 */
internal fun JsonObject.realMeetLink(): String? =
    if ((this["calendar_created"] as? JsonPrimitive)?.booleanOrNull == true) stringParam("meet_link") else null

/** State for a proposal as it arrived in the chat, before this screen confirmed it. */
fun initialMeetingCardState(status: String?, parameters: JsonObject): MeetingCardState =
    when (status) {
        "executed" -> MeetingCardState.Finished(
            succeeded = true,
            message = "Scheduled.",
            meetLink = parameters.realMeetLink(),
            eventLink = parameters.stringParam("event_link")
        )
        "failed" -> MeetingCardState.Finished(
            succeeded = false,
            message = "Couldn't schedule: ${parameters.stringParam("error") ?: "unknown error"}.",
            meetLink = null,
            eventLink = null
        )
        else -> MeetingCardState.AwaitingConfirmation
    }

/** State after the backend answered a confirmation. */
fun meetingResultState(response: ActionProposalResponse): MeetingCardState.Finished {
    if (CalendarChange.handles(response.action_type)) return CalendarChange.resultState(response)
    val succeeded = response.status == "executed"
    val fallback = if (succeeded) {
        "Scheduled."
    } else {
        "Couldn't schedule: ${response.parameters.stringParam("error") ?: "unknown error"}."
    }
    return MeetingCardState.Finished(
        succeeded = succeeded,
        message = response.outcome ?: fallback,
        meetLink = if (succeeded) response.parameters.realMeetLink() else null,
        eventLink = if (succeeded) response.parameters.stringParam("event_link") else null
    )
}
