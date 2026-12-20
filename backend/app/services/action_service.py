"""Action service — validates, proposes, and executes safe device actions."""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action import ActionProposal

logger = logging.getLogger(__name__)

SUPPORTED_ACTIONS = {
    "draft_email",
    "send_email",
    "open_maps",
    "open_app",
    "schedule_meeting",
    "create_calendar_event",
    "send_whatsapp_message",
    "reschedule_meeting",
    "cancel_meeting",
    "update_meeting_attendees",
}

CALENDAR_CHANGES = ("reschedule_meeting", "cancel_meeting", "update_meeting_attendees")


class ActionService:
    """Manages safe Android action proposals and confirmation state machine."""

    @staticmethod
    def validate_action_params(action_type: str, parameters: dict[str, Any]) -> None:
        """Validate untrusted action parameters before proposing."""
        if action_type not in SUPPORTED_ACTIONS:
            actions_str = ", ".join(sorted(SUPPORTED_ACTIONS))
            raise ValueError(f"Unsupported action type '{action_type}'. Supported: {actions_str}")

        if action_type in ("draft_email", "send_email"):
            recipient = parameters.get("recipient", "")
            if recipient and ("@" not in recipient or "." not in recipient):
                raise ValueError("Recipient must be a valid email address")

        elif action_type in ("schedule_meeting", "create_calendar_event"):
            title = parameters.get("title") or parameters.get("summary")
            if not title or not str(title).strip():
                raise ValueError("Meeting or calendar event requires a title")
            date_val = parameters.get("date") or parameters.get("start_time")
            if not date_val:
                raise ValueError("Meeting or calendar event requires a date or start_time")

        elif action_type == "send_whatsapp_message":
            recipient = parameters.get("recipient") or parameters.get("phone")
            message = parameters.get("message") or parameters.get("text")
            if not recipient or not str(recipient).strip():
                raise ValueError("WhatsApp action requires a recipient or phone number")
            if not message or not str(message).strip():
                raise ValueError("WhatsApp action requires a non-empty message")

        elif action_type in CALENDAR_CHANGES:
            if not str(parameters.get("event_id") or "").strip():
                raise ValueError("A calendar change needs the event it applies to")
            if action_type == "reschedule_meeting":
                try:
                    new_start = datetime.fromisoformat(str(parameters.get("new_start_at")))
                except ValueError as err:
                    raise ValueError("Rescheduling needs a valid new start time") from err
                if new_start.tzinfo is None:
                    raise ValueError("The new start time needs a timezone")
            if action_type == "update_meeting_attendees":
                people = list(parameters.get("add") or []) + list(parameters.get("remove") or [])
                if not people:
                    raise ValueError("Say who to add or remove")
                if any("@" not in str(p) for p in people):
                    raise ValueError("Attendees must be email addresses")

        elif action_type == "open_maps":
            destination = parameters.get("destination") or parameters.get("address")
            if not destination or not str(destination).strip():
                raise ValueError("Maps action requires a destination or address")

        elif action_type == "open_app":
            app = parameters.get("package_name") or parameters.get("app_name")
            if not app or not str(app).strip():
                raise ValueError("App action requires a package_name or app_name")

    @staticmethod
    async def propose_action(
        user_id: str,
        action_type: str,
        parameters: dict[str, Any],
        description: str | None,
        session: AsyncSession,
    ) -> ActionProposal:
        """Create a new action proposal awaiting user confirmation."""
        ActionService.validate_action_params(action_type, parameters)

        default_desc = description or f"Action: {action_type.replace('_', ' ').capitalize()}"
        proposal = ActionProposal(
            user_id=str(user_id),
            action_type=action_type,
            parameters=parameters,
            status="awaiting_confirmation",
            description=default_desc,
        )

        session.add(proposal)
        await session.commit()
        await session.refresh(proposal)
        logger.info(f"Proposed safe action {proposal.id} for user {user_id}")
        return proposal

    @staticmethod
    async def get_proposal(
        user_id: str,
        proposal_id: str,
        session: AsyncSession,
    ) -> ActionProposal:
        """Retrieve proposal ensuring user ownership and checking expiration."""
        try:
            prop_uuid = UUID(proposal_id)
        except ValueError as err:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Invalid proposal ID"
            ) from err

        proposal = await session.scalar(
            select(ActionProposal).where(ActionProposal.id == prop_uuid)
        )

        if not proposal or proposal.user_id != str(user_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Action proposal not found"
            )

        # Check expiration
        now = datetime.now(UTC).replace(tzinfo=None)
        if proposal.status == "awaiting_confirmation" and proposal.expires_at < now:
            proposal.status = "expired"
            await session.commit()

        return proposal

    @staticmethod
    async def confirm_action(
        user_id: str,
        proposal_id: str,
        confirmed: bool,
        session: AsyncSession,
    ) -> ActionProposal:
        """Confirm or cancel action proposal."""
        proposal = await ActionService.get_proposal(user_id, proposal_id, session)

        if proposal.status != "awaiting_confirmation":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Action proposal cannot be modified (current status: {proposal.status})",
            )

        now = datetime.now(UTC).replace(tzinfo=None)
        if confirmed and (
            proposal.action_type == "schedule_meeting" or proposal.action_type in CALENDAR_CHANGES
        ):
            # Claim the proposal and commit before touching Google, so a double tap or a
            # retried request can never run it twice: only one claim can succeed.
            claimed = await session.execute(
                update(ActionProposal)
                .where(
                    ActionProposal.id == proposal.id,
                    ActionProposal.status == "awaiting_confirmation",
                )
                .values(status="confirmed", confirmed_at=now)
            )
            await session.commit()
            if claimed.rowcount != 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This action is already being carried out",
                )
            await session.refresh(proposal)
        if confirmed:
            proposal.status = "confirmed"
            proposal.confirmed_at = now

            # Meetings execute on confirmation. The outcome is recorded on the proposal
            # either way: "executed" only if the event or an invitation went through.
            if proposal.action_type == "schedule_meeting":
                from app.services.communication_service import CommunicationService
                from app.services.meeting_time import MeetingTimeError

                params = dict(proposal.parameters or {})
                try:
                    res = await CommunicationService.send_meeting_invitations(
                        user_id=str(user_id),
                        title=params.get("title", "Meeting"),
                        date=params.get("date"),
                        start_time=params.get("start_time"),
                        attendees=params.get("attendees", []),
                        description=params.get("description"),
                        session=session,
                        start_at=params.get("start_at"),
                        timezone=params.get("timezone"),
                        duration_minutes=params.get("duration_minutes"),
                        conference=params.get("conference", True),
                        event_key=str(proposal.id),
                    )
                except MeetingTimeError as e:
                    params["error"] = str(e)
                    proposal.status = "failed"
                except Exception:
                    logger.exception(f"Meeting dispatch failed for proposal {proposal.id}")
                    params["error"] = "Something went wrong while creating the meeting"
                    proposal.status = "failed"
                else:
                    for key in (
                        "meet_link",
                        "event_link",
                        "calendar_created",
                        "requires_calendar_reauth",
                        "sent_to",
                        "failed_to",
                        "no_email",
                        "error",
                        "when",
                    ):
                        if key in res:
                            params[key] = res[key]
                    if res.get("calendar_outcome_unknown"):
                        params["error"] = res.get("error")
                        params["outcome_unknown"] = True
                        proposal.status = "failed"
                    elif res.get("calendar_created") or res.get("sent_to"):
                        proposal.status = "executed"
                    else:
                        proposal.status = "failed"
                        params["error"] = res.get("error") or (
                            "Neither the calendar event nor any invitation went through"
                        )
                proposal.parameters = params
            elif proposal.action_type in CALENDAR_CHANGES:
                params = dict(proposal.parameters or {})
                proposal.status = await ActionService._apply_calendar_change(
                    str(user_id), proposal.action_type, params, session
                )
                proposal.parameters = params
        else:
            proposal.status = "cancelled"

        await session.commit()
        await session.refresh(proposal)
        logger.info(f"Action proposal {proposal.id} status updated to {proposal.status}")
        return proposal

    @staticmethod
    async def _apply_calendar_change(
        user_id: str, action_type: str, params: dict[str, Any], session: AsyncSession
    ) -> str:
        """Apply a confirmed calendar change. Returns "executed" only when Google's reply
        shows the change; otherwise "failed", with the reason in params["error"]."""
        from app.services import calendar_service as cal
        from app.services.meeting_time import format_meeting_start, get_timezone
        from app.services.subscription_service import SubscriptionService

        # Checked again at confirm time: the trial may have ended since the proposal was made.
        if not await SubscriptionService.has_premium_access_by_id(user_id, session):
            params["error"] = "Calendar changes need a premium plan. Your free trial has ended."
            params["requires_premium"] = True
            return "failed"
        _account, token = await cal.google_access(user_id, session)
        if not token:
            params["error"] = "No Google account with calendar access is connected"
            return "failed"
        event_id = params["event_id"]
        try:
            if action_type == "reschedule_meeting":
                tz_name = params.get("timezone") or cal.user_timezone(None)
                new_start = datetime.fromisoformat(params["new_start_at"])
                if new_start <= datetime.now(UTC):
                    params["error"] = "That new time has already passed"
                    return "failed"
                event = await cal.reschedule(token, event_id, new_start, tz_name)
                params["new_when"] = format_meeting_start(
                    event.start.astimezone(get_timezone(tz_name))
                )
            elif action_type == "cancel_meeting":
                await cal.cancel(token, event_id)
            else:
                add, remove = list(params.get("add") or []), list(params.get("remove") or [])
                _event, added, removed = await cal.change_attendees(token, event_id, add, remove)
                params["added"], params["removed"] = added, removed
                done = {e.lower() for e in added + removed}
                params["unchanged"] = [e for e in add + remove if e.lower() not in done]
        except cal.CalendarError as e:
            params["error"] = str(e)
            params["requires_calendar_reauth"] = e.needs_reauth
            return "failed"
        except Exception:
            logger.exception(f"Calendar change {action_type} failed for user {user_id}")
            params["error"] = "Something went wrong while changing the calendar"
            return "failed"
        return "executed"

    @staticmethod
    async def list_proposals(
        user_id: str,
        status_filter: str | None,
        session: AsyncSession,
    ) -> list[ActionProposal]:
        """List all action proposals for user, updating expired ones."""
        query = select(ActionProposal).where(ActionProposal.user_id == str(user_id))
        if status_filter:
            query = query.where(ActionProposal.status == status_filter)
        query = query.order_by(ActionProposal.created_at.desc())
        result = await session.scalars(query)
        proposals = list(result.all())

        now = datetime.now(UTC).replace(tzinfo=None)
        changed = False
        for p in proposals:
            if p.status == "awaiting_confirmation" and p.expires_at < now:
                p.status = "expired"
                changed = True
        if changed:
            await session.commit()

        return proposals
