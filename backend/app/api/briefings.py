"""Briefing API endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db.session import get_db_session
from app.middleware.auth import require_premium
from app.models.user import User
from app.schemas.briefing import BriefingPreferences, BriefingResponse
from app.services.briefing_service import BriefingService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/briefings",
    tags=["briefings"],
    dependencies=[Depends(require_premium)],
)

CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


@router.get("/today", response_model=BriefingResponse)
async def get_today_briefing(
    current_user: CurrentUser,
    session: DbSession,
) -> BriefingResponse:
    """Get today's proactive daily briefing."""
    return await BriefingService.get_daily_briefing(
        user=current_user,
        session=session,
    )


@router.get("/preferences", response_model=BriefingPreferences)
async def get_briefing_preferences(
    current_user: CurrentUser,
) -> BriefingPreferences:
    """Get briefing preferences."""
    prefs = current_user.preferences or {}
    return BriefingPreferences(
        opt_in=prefs.get("briefing_opt_in", True),
        quiet_hours_start=prefs.get("quiet_hours_start", 22),
        quiet_hours_end=prefs.get("quiet_hours_end", 7),
        morning_time=prefs.get("morning_time", "08:00"),
    )


@router.patch("/preferences", response_model=BriefingPreferences)
async def update_briefing_preferences(
    preferences: BriefingPreferences,
    current_user: CurrentUser,
    session: DbSession,
) -> BriefingPreferences:
    """Update briefing opt-in and quiet hours preferences."""
    return await BriefingService.update_preferences(
        user=current_user,
        prefs=preferences,
        session=session,
    )


@router.post("/chat")
async def post_briefing_to_chat(
    current_user: CurrentUser,
    session: DbSession,
) -> dict:
    """Raghvi tells today's briefing in the chat, once a day, when the user first opens
    it. Returns the message she added, or ``{"message": null}`` when there is none to add:
    briefings off, already told today, or the user has already talked to her today.
    """
    from datetime import UTC, datetime, time

    from sqlalchemy import func, select

    from app.models.message import Message
    from app.services.briefing_service import opted_in
    from app.services.chat import ChatService

    prefs = current_user.preferences or {}
    now_local = BriefingService.local_now(current_user)
    today = now_local.date().isoformat()
    if not opted_in(prefs) or prefs.get("briefing_chat_date") == today:
        return {"message": None}

    conversation = await ChatService.get_or_create_conversation(current_user.id, session)
    day_start = (
        datetime.combine(now_local.date(), time(0), now_local.tzinfo)
        .astimezone(UTC)
        .replace(tzinfo=None)
    )
    talked_today = await session.scalar(
        select(func.count())
        .select_from(Message)
        .where(Message.conversation_id == conversation.id, Message.created_at >= day_start)
    )
    if talked_today:
        # Mid-conversation, an unasked summary would be out of place.
        await BriefingService.mark(current_user, "briefing_chat_date", today, session)
        return {"message": None}

    briefing = await BriefingService.get_daily_briefing(current_user, session)
    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=f"{briefing.greeting} {briefing.summary}",
    )
    session.add(message)
    prefs = dict(current_user.preferences or {})
    prefs["briefing_chat_date"] = today
    current_user.preferences = prefs
    await session.commit()
    return {
        "message": {
            "id": str(message.id),
            "role": message.role,
            "content": message.content,
            "created_at": message.created_at.isoformat(),
        }
    }
