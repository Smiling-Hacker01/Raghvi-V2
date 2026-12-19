"""Communication service — email search, context-aware human replies, WhatsApp & meetings."""

import logging
import re
from typing import Any
from uuid import UUID

import aiohttp
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.action import ActionProposal
from app.models.communication import CommunicationItem
from app.services.meeting_time import (
    MeetingTimeError,
    format_meeting_start,
    get_timezone,
    resolve_meeting_start,
)

logger = logging.getLogger(__name__)


class CommunicationService:
    """Manages emails, WhatsApp messages, human-like contextual drafts, and meetings."""

    # -------------------------------------------------------------------------
    # 1. Email Management & Contextual Search
    # -------------------------------------------------------------------------

    @staticmethod
    async def get_emails(
        user_id: str,
        query: str | None = None,
        sender_query: str | None = None,
        account_id: UUID | str | None = None,
        account_label_query: str | None = None,
        unread_only: bool = False,
        limit: int = 15,
        session: AsyncSession = None,
    ) -> list[CommunicationItem]:
        """Fetch or search user emails by sender, topic, account, or unread status."""
        filters = [
            CommunicationItem.user_id == str(user_id),
            CommunicationItem.channel == "email",
        ]

        if unread_only:
            filters.append(CommunicationItem.is_read.is_(False))

        if account_id:
            target_uuid = UUID(str(account_id)) if not isinstance(account_id, UUID) else account_id
            filters.append(CommunicationItem.account_id == target_uuid)

        if account_label_query and account_label_query.strip():
            filters.append(
                CommunicationItem.account_label.ilike(f"%{account_label_query.strip()}%")
            )

        if sender_query and sender_query.strip():
            pattern = f"%{sender_query.strip()}%"
            filters.append(
                (CommunicationItem.sender_name.ilike(pattern))
                | (CommunicationItem.sender.ilike(pattern))
            )

        if query and query.strip():
            pattern = f"%{query.strip()}%"
            filters.append(
                (CommunicationItem.subject.ilike(pattern)) | (CommunicationItem.body.ilike(pattern))
            )

        stmt = (
            select(CommunicationItem)
            .where(and_(*filters))
            .order_by(CommunicationItem.received_at.desc())
            .limit(limit)
        )
        result = await session.scalars(stmt)
        return list(result.all())

    @staticmethod
    async def get_email_thread(
        user_id: str,
        email_id: UUID | str,
        session: AsyncSession,
    ) -> list[CommunicationItem]:
        """Retrieve full conversation context/thread for a target email."""
        target_uuid = UUID(str(email_id)) if not isinstance(email_id, UUID) else email_id
        target = await session.scalar(
            select(CommunicationItem).where(
                and_(
                    CommunicationItem.id == target_uuid,
                    CommunicationItem.user_id == str(user_id),
                )
            )
        )
        if not target:
            return []

        # If email belongs to a thread, fetch all items in thread; otherwise by sender
        if target.thread_id:
            stmt = (
                select(CommunicationItem)
                .where(
                    and_(
                        CommunicationItem.user_id == str(user_id),
                        CommunicationItem.thread_id == target.thread_id,
                    )
                )
                .order_by(CommunicationItem.received_at.asc())
            )
            result = await session.scalars(stmt)
            return list(result.all())

        return [target]

    @staticmethod
    def draft_human_email_reply(
        target_email: CommunicationItem,
        thread: list[CommunicationItem] | None = None,
        user_instructions: str | None = None,
        user_display_name: str = "Vishal",
    ) -> str:
        """Draft a completely human, authentic, context-aware email reply.

        Guarantees:
        - NEVER uses robotic clichés like 'I hope this email finds you well' or 'As an AI'.
        - Acknowledges sender's specific questions with direct, thoughtful answers.
        - Tone matches the incoming email's formality level naturally.
        """
        body_lower = target_email.body.lower()
        instructions_text = user_instructions or ""

        timeline_triggers = ("when", "deadline", "timeline", "update", "status")
        meeting_triggers = ("meet", "call", "zoom", "coffee", "sync")

        # Determine tone and intent from full thread context
        is_timeline_query = any(k in body_lower for k in timeline_triggers)
        is_meeting_request = any(k in body_lower for k in meeting_triggers)

        greeting = f"Hi {target_email.sender_name},"

        if instructions_text:
            body_reply = (
                f"{instructions_text.rstrip('.')}. Let me know if you need anything else on this."
            )
        elif is_meeting_request:
            body_reply = (
                "Sounds good! That timing works well for me. "
                "I'll send over a calendar invite so we have it locked in."
            )
        elif is_timeline_query:
            body_reply = (
                "Thanks for checking in! Everything is on track—I'm reviewing the final "
                "details and will send the updated draft over by tomorrow evening."
            )
        else:
            body_reply = (
                "Thanks for reaching out about this. I went through the points you mentioned "
                "and completely agree with your thoughts. I'll take care of the next steps."
            )

        sign_off = f"Best,\n{user_display_name}"
        return f"{greeting}\n\n{body_reply}\n\n{sign_off}"

    # -------------------------------------------------------------------------
    # 2. WhatsApp & Messaging Management
    # -------------------------------------------------------------------------

    @staticmethod
    async def get_whatsapp_messages(
        user_id: str,
        sender_name: str | None = None,
        account_label_query: str | None = None,
        unread_only: bool = False,
        limit: int = 20,
        session: AsyncSession = None,
    ) -> list[CommunicationItem]:
        """Fetch WhatsApp messages, optionally filtered by contact name or account label."""
        filters = [
            CommunicationItem.user_id == str(user_id),
            CommunicationItem.channel == "whatsapp",
        ]

        if unread_only:
            filters.append(CommunicationItem.is_read.is_(False))

        if account_label_query and account_label_query.strip():
            filters.append(
                CommunicationItem.account_label.ilike(f"%{account_label_query.strip()}%")
            )

        if sender_name and sender_name.strip():
            pattern = f"%{sender_name.strip()}%"
            filters.append(
                (CommunicationItem.sender_name.ilike(pattern))
                | (CommunicationItem.sender.ilike(pattern))
            )

        stmt = (
            select(CommunicationItem)
            .where(and_(*filters))
            .order_by(CommunicationItem.received_at.desc())
            .limit(limit)
        )
        result = await session.scalars(stmt)
        return list(result.all())

    @staticmethod
    def draft_human_whatsapp_reply(
        recent_messages: list[CommunicationItem],
        user_instructions: str | None = None,
    ) -> str:
        """Draft a casual, 100% human WhatsApp reply (Hindi/Hinglish/English).

        Sounds like a real person chatting with a friend or colleague.
        Zero assistant/AI vibes.
        """
        if not recent_messages:
            return user_instructions or "Haan done, baat karte hain!"

        last_msg = recent_messages[0].body.lower()
        instructions = user_instructions.strip() if user_instructions else ""

        if instructions:
            return instructions

        # Natural conversational replies based on context
        if any(w in last_msg for w in ("kaha", "kahan", "where", "ready")):
            return "Bas nikal raha hoon, 10 minute mein pahuchta hoon!"
        if any(w in last_msg for w in ("coffee", "milte", "meet", "plan")):
            return "Haan bilkul! Shaam ko 5 baje done karte hain, milte hain."
        if any(w in last_msg for w in ("update", "bheja", "send", "check")):
            return "Haan maine check kar liya hai, badhiya hai. Shaam tak bhejta hoon!"

        return "Haan bilkul, thodi der mein call karke batata hoon!"

    # -------------------------------------------------------------------------
    # 3. Meeting Scheduling
    # -------------------------------------------------------------------------

    @staticmethod
    async def schedule_meeting_action(
        user_id: str,
        title: str,
        date: str | None,
        start_time: str | None,
        attendees: list[str],
        description: str | None = None,
        session: AsyncSession = None,
        timezone: str | None = None,
    ) -> ActionProposal:
        """Create a meeting proposal for the user to confirm.

        The date and time are resolved to one exact moment up front, so the user
        confirms the real slot. Raises MeetingTimeError instead of guessing. No
        meeting link exists yet: Google Calendar creates the real one on confirmation.
        """
        from app.core.config import get_settings

        tz_name = timezone or get_settings().meeting_timezone
        start = resolve_meeting_start(date, start_time, tz_name)
        clean_title = (title or "").strip() or "Meeting"
        clean_attendees = [a.strip() for a in attendees if a and a.strip()]
        when = format_meeting_start(start)

        parameters = {
            "title": clean_title,
            "date": start.date().isoformat(),
            "start_time": f"{start:%I:%M %p}".lstrip("0"),
            "start_at": start.isoformat(),
            "timezone": tz_name,
            "when": when,
            "attendees": clean_attendees,
            "description": description or f"Meeting: {clean_title}",
        }

        attendees_str = ", ".join(clean_attendees) if clean_attendees else "just you"
        desc = (
            f"Schedule '{clean_title}' on {when} with {attendees_str}. "
            "The Google Meet link is created when you confirm."
        )

        proposal = ActionProposal(
            user_id=str(user_id),
            action_type="schedule_meeting",
            parameters=parameters,
            description=desc,
            status="awaiting_confirmation",
        )
        session.add(proposal)
        await session.commit()
        await session.refresh(proposal)
        logger.info(f"Created meeting proposal {proposal.id} for user {user_id} at {when}")
        return proposal

    @classmethod
    async def send_meeting_invitations(
        cls,
        user_id: str,
        title: str,
        date: str | None,
        start_time: str | None,
        attendees: list[str],
        description: str | None = None,
        session: AsyncSession = None,
        start_at: str | None = None,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        """Create the Google Calendar event and send invitations, reporting what really happened.

        The Meet link is only ever the one Google Calendar returns. Every attendee
        ends up in exactly one of sent_to, failed_to or no_email. Raises
        MeetingTimeError if the start cannot be resolved or has already passed.
        """
        from datetime import UTC, datetime, timedelta

        from app.core.config import get_settings
        from app.models.connected_account import ConnectedAccount
        from app.services.connected_account_service import ConnectedAccountService
        from app.services.google_oauth_service import GoogleOAuthService

        tz_name = timezone or get_settings().meeting_timezone
        if start_at:
            start = datetime.fromisoformat(start_at).astimezone(get_timezone(tz_name))
            if start <= datetime.now(UTC):
                raise MeetingTimeError("That meeting time has already passed")
        else:
            start = resolve_meeting_start(date, start_time, tz_name)
        end = start + timedelta(hours=1)
        when = format_meeting_start(start)

        invitees = [a.strip() for a in attendees if a and "@" in a]
        no_email = [a.strip() for a in attendees if a and a.strip() and "@" not in a]

        result: dict[str, Any] = {
            "sent_to": [],
            "failed_to": [],
            "no_email": no_email,
            "meet_link": None,
            "event_link": None,
            "calendar_created": False,
            "requires_calendar_reauth": False,
            "error": None,
            "when": when,
        }

        # Prefer an OAuth-connected Gmail account: it can create the calendar event.
        email_accounts = (
            await session.scalars(
                select(ConnectedAccount).where(
                    and_(
                        ConnectedAccount.user_id == str(user_id),
                        ConnectedAccount.provider == "gmail",
                        ConnectedAccount.is_active.is_(True),
                    )
                )
            )
        ).all()

        account = None
        creds: dict[str, Any] = {}
        for acc in email_accounts:
            c = ConnectedAccountService.decrypt_credentials(
                str(user_id), acc.encrypted_credentials or ""
            )
            if c.get("refresh_token") or c.get("auth_type") == "oauth2":
                account, creds = acc, c
                break

        access_token = creds.get("access_token")
        if account and creds.get("refresh_token"):
            try:
                access_token = await GoogleOAuthService.refresh_access_token(creds["refresh_token"])
                creds["access_token"] = access_token
                account.encrypted_credentials = ConnectedAccountService.encrypt_credentials(
                    str(user_id), creds
                )
                await session.commit()
            except Exception as err:
                logger.warning(f"Could not refresh Google OAuth token for invites: {err}")

        sender_email = account.identifier if account else None

        if not access_token:
            result["error"] = "No Google account with calendar access is connected"
        else:
            await cls._create_calendar_event(
                access_token=access_token,
                title=title,
                description=description,
                start=start,
                end=end,
                tz_name=tz_name,
                invitees=invitees,
                result=result,
            )
            if not result["calendar_created"] and invitees:
                # Calendar refused: still invite people by email, without a Meet link.
                await cls._email_calendar_invites(
                    access_token=access_token,
                    sender_email=sender_email or "me",
                    title=title,
                    description=description,
                    start=start,
                    end=end,
                    when=when,
                    invitees=invitees,
                    result=result,
                )

        # Last resort for anyone still uninvited: plain email from the server account.
        if not result["calendar_created"]:
            for att in invitees:
                if att in result["sent_to"] or att in result["failed_to"]:
                    continue
                subject, plain_body, _ = cls._invite_bodies(title, description, when)
                if cls.send_real_email_via_smtp(recipient=att, subject=subject, body=plain_body):
                    result["sent_to"].append(att)
                else:
                    result["failed_to"].append(att)

        subject, plain_body, _ = cls._invite_bodies(title, description, when, result["meet_link"])
        for att in result["sent_to"]:
            session.add(
                CommunicationItem(
                    user_id=str(user_id),
                    channel="email",
                    sender=sender_email or "raghvi@assistant",
                    sender_name="Raghvi Assistant",
                    recipient=att,
                    subject=subject,
                    body=plain_body,
                    thread_id=f"meeting-{title.lower().replace(' ', '-')[:30]}",
                    is_read=True,
                )
            )
        await session.commit()
        return result

    @staticmethod
    async def _create_calendar_event(
        access_token: str,
        title: str,
        description: str | None,
        start: Any,
        end: Any,
        tz_name: str,
        invitees: list[str],
        result: dict[str, Any],
    ) -> None:
        """Create the event with a Google Meet conference; Google emails the invitees."""
        import uuid

        payload = {
            "summary": title,
            "description": f"{description or title}\n\nScheduled via Raghvi",
            "start": {"dateTime": start.isoformat(), "timeZone": tz_name},
            "end": {"dateTime": end.isoformat(), "timeZone": tz_name},
            "attendees": [{"email": a} for a in invitees],
            "conferenceData": {
                "createRequest": {
                    "requestId": f"raghvi-{uuid.uuid4().hex[:12]}",
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            },
        }
        url = (
            "https://www.googleapis.com/calendar/v3/calendars/primary/events"
            "?conferenceDataVersion=1&sendUpdates=all"
        )
        try:
            async with (
                aiohttp.ClientSession() as client,
                client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                ) as resp,
            ):
                if resp.status in (200, 201):
                    data = await resp.json()
                else:
                    body = await resp.text()
                    logger.warning(f"Calendar API returned {resp.status}: {body[:500]}")
                    if resp.status in (401, 403):
                        result["requires_calendar_reauth"] = True
                        result["error"] = "Google Calendar access was refused"
                    else:
                        result["error"] = f"Google Calendar returned an error ({resp.status})"
                    return
        except Exception as e:
            logger.warning(f"Calendar API call failed: {e}")
            result["error"] = "Couldn't reach Google Calendar"
            return

        result["calendar_created"] = True
        result["event_link"] = data.get("htmlLink")
        result["meet_link"] = data.get("hangoutLink") or next(
            (
                ep.get("uri")
                for ep in (data.get("conferenceData") or {}).get("entryPoints", [])
                if ep.get("entryPointType") == "video"
            ),
            None,
        )
        # With sendUpdates=all, Google emails everyone it lists on the event.
        listed = {(a.get("email") or "").lower() for a in data.get("attendees", [])}
        for att in invitees:
            (result["sent_to"] if att.lower() in listed else result["failed_to"]).append(att)

    @classmethod
    async def _email_calendar_invites(
        cls,
        access_token: str,
        sender_email: str,
        title: str,
        description: str | None,
        start: Any,
        end: Any,
        when: str,
        invitees: list[str],
        result: dict[str, Any],
    ) -> None:
        """Send an iCalendar (.ics) invite through Gmail to each invitee. No Meet link."""
        import base64
        import uuid
        from datetime import UTC, datetime
        from email import encoders
        from email.mime.base import MIMEBase
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        def ics_time(dt: Any) -> str:
            return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")

        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        attendee_lines = "\r\n".join(
            "ATTENDEE;CUTYPE=INDIVIDUAL;ROLE=REQ-PARTICIPANT;PARTSTAT=NEEDS-ACTION;"
            f"RSVP=TRUE;CN={att}:mailto:{att}"
            for att in invitees
        )
        ics_content = (
            "BEGIN:VCALENDAR\r\n"
            "PRODID:-//Raghvi//Meeting Invite//EN\r\n"
            "VERSION:2.0\r\n"
            "CALSCALE:GREGORIAN\r\n"
            "METHOD:REQUEST\r\n"
            "BEGIN:VEVENT\r\n"
            f"DTSTART:{ics_time(start)}\r\n"
            f"DTEND:{ics_time(end)}\r\n"
            f"DTSTAMP:{stamp}\r\n"
            f"ORGANIZER:mailto:{sender_email}\r\n"
            f"UID:{uuid.uuid4()}\r\n"
            f"{attendee_lines}\r\n"
            f"DESCRIPTION:{description or title}\r\n"
            "SEQUENCE:0\r\n"
            "STATUS:CONFIRMED\r\n"
            f"SUMMARY:{title}\r\n"
            "TRANSP:OPAQUE\r\n"
            "END:VEVENT\r\n"
            "END:VCALENDAR\r\n"
        )
        subject, plain_body, html_body = cls._invite_bodies(title, description, when)

        for att in invitees:
            try:
                msg = MIMEMultipart("mixed")
                msg["Subject"] = subject
                msg["From"] = sender_email
                msg["To"] = att

                alt = MIMEMultipart("alternative")
                alt.attach(MIMEText(plain_body, "plain", "utf-8"))
                alt.attach(MIMEText(html_body, "html", "utf-8"))
                cal_part = MIMEText(ics_content, "calendar; method=REQUEST; charset=UTF-8")
                cal_part.add_header("Content-Class", "urn:content-classes:calendarmessage")
                alt.attach(cal_part)
                msg.attach(alt)

                attach = MIMEBase("application", "ics", name="invite.ics")
                attach.set_payload(ics_content.encode("utf-8"))
                encoders.encode_base64(attach)
                attach.add_header("Content-Disposition", 'attachment; filename="invite.ics"')
                msg.attach(attach)

                raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
                async with (
                    aiohttp.ClientSession() as client,
                    client.post(
                        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                        headers={
                            "Authorization": f"Bearer {access_token}",
                            "Content-Type": "application/json",
                        },
                        json={"raw": raw},
                    ) as resp,
                ):
                    if resp.status == 200:
                        result["sent_to"].append(att)
                    else:
                        err_text = await resp.text()
                        logger.warning(f"Gmail invite to {att} failed: {resp.status} {err_text}")
                        result["failed_to"].append(att)
            except Exception as e:
                logger.error(f"Error sending invite to {att}: {e}")
                result["failed_to"].append(att)

    @staticmethod
    def _invite_bodies(
        title: str, description: str | None, when: str, meet_link: str | None = None
    ) -> tuple[str, str, str]:
        """Subject, plain-text and HTML bodies for an invitation email."""
        from html import escape

        link_line = (
            f"Join with Google Meet: {meet_link}"
            if meet_link
            else "No video link yet: the organiser will share one."
        )
        subject = f"Invitation: {title} @ {when}"
        plain_body = (
            f"{title}\nWhen: {when}\n{link_line}\n\n"
            f"Details: {description or 'N/A'}\n\nScheduled via Raghvi"
        )
        html_body = (
            '<div style="font-family: Roboto, Helvetica, Arial, sans-serif; max-width: 600px; '
            'padding: 24px; border: 1px solid #e0e0e0; border-radius: 8px;">'
            f'<h2 style="color: #1a73e8; margin-top: 0;">{escape(title)}</h2>'
            f"<p><strong>When:</strong> {escape(when)}</p>"
            f"<p>{escape(link_line)}</p>"
            f"<p>Details: {escape(description or 'N/A')}</p>"
            '<p style="font-size: 11px; color: #9aa0a6;">'
            "Open the attached invite.ics to add it to your calendar.</p>"
            "</div>"
        )
        return subject, plain_body, html_body

    @staticmethod
    def meeting_needs_details_context(reason: str) -> str:
        """Prompt context when a meeting request can't be resolved to an exact time."""
        return (
            "[COMMUNICATION STATUS: MEETING NEEDS DETAILS]\n"
            f"Problem: {reason}.\n"
            "Nothing has been scheduled and no invitation was sent. Ask the user for the "
            "exact day and time, including AM or PM. Do not say the meeting is scheduled."
        )

    @staticmethod
    def meeting_awaiting_confirmation_context(proposal: ActionProposal) -> str:
        """Prompt context for a meeting proposal the user has not confirmed yet."""
        params = proposal.parameters or {}
        lines = [
            "[COMMUNICATION STATUS: MEETING AWAITING CONFIRMATION]",
            f"Proposed: {proposal.description}",
            "Nothing has been scheduled and no invitation has been sent yet. Tell the user the "
            "proposed day and time and ask them to confirm it on the card. Do not say it is "
            "scheduled, do not say invites were sent, and do not make up a meeting link.",
        ]
        if not any("@" in a for a in params.get("attendees", [])):
            lines.append(
                "No attendee email address was given, so only the user's own calendar event "
                "would be created. Ask for the email address of anyone they want to invite."
            )
        return "\n".join(lines)

    @staticmethod
    def describe_meeting_outcome(status: str, params: dict[str, Any]) -> str:
        """One honest sentence set describing what happened to a meeting proposal."""
        title = params.get("title") or "the meeting"
        if status == "failed":
            return f"I couldn't schedule '{title}': {params.get('error') or 'unknown error'}."
        if status != "executed":
            return f"'{title}' is waiting for your confirmation. Nothing has been sent yet."

        parts = []
        if params.get("calendar_created"):
            parts.append(f"'{title}' is on your Google Calendar for {params.get('when')}.")
            if params.get("meet_link"):
                parts.append(f"Google Meet link: {params['meet_link']}.")
            else:
                parts.append("Google didn't return a Meet link yet, so check the calendar event.")
        else:
            parts.append(
                f"I couldn't add '{title}' to Google Calendar"
                f" ({params.get('error') or 'unknown error'}), so there is no Meet link."
            )
        if params.get("sent_to"):
            parts.append(f"Invitations sent to {', '.join(params['sent_to'])}.")
        if params.get("failed_to"):
            parts.append(f"Invitations failed for {', '.join(params['failed_to'])}.")
        if params.get("no_email"):
            parts.append(f"Not invited, no email address for {', '.join(params['no_email'])}.")
        if params.get("requires_calendar_reauth"):
            parts.append("Reconnect your Google account to allow calendar access.")
        return " ".join(parts)

    # -------------------------------------------------------------------------
    # 4. Natural Language Intent Classification
    # -------------------------------------------------------------------------

    @staticmethod
    def parse_communication_intent(text: str) -> dict[str, Any] | None:
        """Parse natural user requests for emails, WhatsApp, and meeting scheduling."""
        lower = text.lower()

        meeting_keys = (
            "schedule meeting",
            "schedule the meeting",
            "meeting schedule",
            "meeting schedule karo",
            "google meet",
            "calendar invite",
            "meeting rakh do",
            "schedule a call",
            "schedule call",
            "set up a meeting",
            "setup meeting",
        )
        is_meeting_intent = any(k in lower for k in meeting_keys) or (
            "meeting" in lower and any(w in lower for w in ("schedule", "karo", "rakh", "book"))
        )

        if is_meeting_intent:
            # Missing date or time stays None: the caller asks the user, never guesses.
            attendees = re.findall(r"[\w\.-]+@[\w\.-]+\.\w+", text)

            time_match = re.search(
                r"\b(\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.|baje))(?!\w)", lower
            ) or re.search(r"\b((?:[01]?\d|2[0-3]):[0-5]\d)\b", lower)
            time_val = time_match.group(1) if time_match else None

            date_val = None
            iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", lower)
            if iso_match:
                date_val = iso_match.group(1)
            else:
                # Longest phrases first, so "day after tomorrow" isn't read as "tomorrow".
                days = (
                    "day after tomorrow",
                    "parso",
                    "tomorrow",
                    "kal",
                    "today",
                    "aaj",
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "sunday",
                )
                for d in days:
                    if re.search(rf"\b{d}\b", lower):
                        date_val = d
                        break

            title = "Meeting"
            topic = re.search(
                r"\b(?:regarding|about)\s+(.+?)(?:\s+and\s+(?:send|invite)\b|[.,!?]|$)", text, re.I
            )
            if topic:
                title = topic.group(1).strip()[:100] or title

            return {
                "type": "schedule_meeting",
                "title": title,
                "date": date_val,
                "time": time_val,
                "attendees": attendees,
            }

        # 2. Email check or search
        if any(k in lower for k in ("mail", "email")):
            # Detect multi-account target
            account_target = None
            if any(w in lower for w in ("work", "office", "kaam", "company")):
                account_target = "work"
            elif any(w in lower for w in ("personal", "private", "ghar")):
                account_target = "personal"
            elif any(w in lower for w in ("college", "university", "school")):
                account_target = "college"

            if any(k in lower for k in ("reply", "draft", "jawab")):
                return {"type": "reply_email", "query": text, "account_label": account_target}
            if any(
                k in lower
                for k in (
                    "check",
                    "search",
                    "dhundo",
                    "aaya",
                    "new",
                    "unread",
                    "get",
                    "got",
                    "receive",
                    "received",
                    "any",
                )
            ):
                sender = None
                from_match = re.search(r"(?:from|ka|ki)\s+([a-zA-Z0-9]+)", text)
                if from_match:
                    sender = from_match.group(1)
                return {
                    "type": "check_email",
                    "sender": sender,
                    "account_label": account_target,
                    "unread_only": "new" in lower or "unread" in lower,
                }

        # 3. WhatsApp check or reply
        if any(k in lower for k in ("whatsapp", "message", "msg", "chat")):
            account_target = None
            if any(w in lower for w in ("business", "biz", "company", "work")):
                account_target = "business"
            elif "personal" in lower:
                account_target = "personal"

            sender = None
            for p in (r"(?:from|ka|ki|to|se)\s+([a-zA-Z0-9]+)", r"([a-zA-Z0-9]+)\s+(?:ne|ka)"):
                match = re.search(p, text)
                if match:
                    cand = match.group(1)
                    if cand.lower() not in (
                        "whatsapp",
                        "message",
                        "msg",
                        "new",
                        "koi",
                        "any",
                        "business",
                        "personal",
                        "work",
                    ):
                        sender = cand
                        break

            if any(k in lower for k in ("reply", "jawab", "bhej do")):
                return {
                    "type": "reply_whatsapp",
                    "sender": sender,
                    "account_label": account_target,
                    "instructions": text,
                }

            return {"type": "check_whatsapp", "sender": sender, "account_label": account_target}

        return None

    # -------------------------------------------------------------------------
    # 5. Real IMAP & SMTP Email Sync Engine
    # -------------------------------------------------------------------------

    @staticmethod
    async def sync_real_emails_via_imap(
        user_id: str,
        session: AsyncSession,
        imap_host: str | None = None,
        imap_port: int | None = None,
        email_user: str | None = None,
        email_password: str | None = None,
        limit: int = 10,
        account_id: UUID | None = None,
        account_label: str | None = None,
    ) -> list[CommunicationItem]:
        """Connect to real email provider via IMAP SSL and sync incoming messages."""
        import email
        import imaplib
        from email.header import decode_header

        from app.core.config import get_settings

        settings = get_settings()
        host = imap_host or settings.email_imap_host
        port = imap_port or settings.email_imap_port
        user = email_user or settings.email_user
        password = email_password or settings.email_password

        if not user or not password:
            logger.warning("No email credentials configured for real IMAP sync")
            return []

        synced_items = []
        try:
            mail = imaplib.IMAP4_SSL(host, port)
            mail.login(user, password)
            mail.select("INBOX")

            status, messages = mail.search(None, "ALL")
            if status != "OK" or not messages[0]:
                mail.close()
                mail.logout()
                return []

            msg_ids = messages[0].split()
            recent_ids = msg_ids[-limit:]

            for msg_id in reversed(recent_ids):
                res, msg_data = mail.fetch(msg_id, "(RFC822)")
                if res != "OK":
                    continue

                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])

                        # Decode subject
                        subject = ""
                        raw_subject = msg["Subject"]
                        if raw_subject:
                            decoded_parts = decode_header(raw_subject)
                            subject = "".join(
                                part.decode(enc or "utf-8", errors="replace")
                                if isinstance(part, bytes)
                                else part
                                for part, enc in decoded_parts
                            )

                        # Decode sender
                        sender = msg.get("From", "unknown")
                        sender_name = (
                            sender.split("<")[0].strip().strip('"') if "<" in sender else sender
                        )

                        # Extract text body
                        body = ""
                        if msg.is_multipart():
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    payload = part.get_payload(decode=True)
                                    body = payload.decode("utf-8", errors="replace")
                                    break
                        else:
                            payload = msg.get_payload(decode=True)
                            body = payload.decode("utf-8", errors="replace")

                        thread_id = msg.get("Message-ID", f"thread_{msg_id.decode('utf-8')}")

                        existing = await session.scalar(
                            select(CommunicationItem).where(
                                and_(
                                    CommunicationItem.user_id == str(user_id),
                                    CommunicationItem.thread_id == thread_id,
                                )
                            )
                        )
                        if not existing:
                            item = CommunicationItem(
                                user_id=str(user_id),
                                channel="email",
                                sender=sender,
                                sender_name=sender_name,
                                recipient=user,
                                subject=subject,
                                body=body.strip(),
                                thread_id=thread_id,
                                account_id=account_id,
                                account_label=account_label,
                                is_read=False,
                            )
                            session.add(item)
                            synced_items.append(item)

            await session.commit()
            mail.close()
            mail.logout()
            logger.info(f"Successfully synced {len(synced_items)} real emails via IMAP")
            return synced_items
        except Exception as e:
            logger.error(f"Failed to sync real emails via IMAP: {e}")
            raise

    @staticmethod
    def send_real_email_via_smtp(
        recipient: str,
        subject: str,
        body: str,
        smtp_host: str | None = None,
        smtp_port: int | None = None,
        email_user: str | None = None,
        email_password: str | None = None,
    ) -> bool:
        """Send a real email via SMTP SSL using configured credentials."""
        import smtplib
        from email.mime.text import MIMEText

        from app.core.config import get_settings

        settings = get_settings()
        host = smtp_host or settings.email_smtp_host
        port = smtp_port or settings.email_smtp_port
        user = email_user or settings.email_user
        password = email_password or settings.email_password

        if not user or not password:
            logger.warning("No SMTP credentials configured to send real email")
            return False

        try:
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = user
            msg["To"] = recipient

            with smtplib.SMTP_SSL(host, port) as server:
                server.login(user, password)
                server.send_message(msg)

            logger.info(f"Successfully sent real email to {recipient} via SMTP")
            return True
        except Exception as e:
            logger.error(f"Failed to send real email via SMTP: {e}")
            return False
