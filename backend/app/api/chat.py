"""Chat endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db.session import get_db_session
from app.models.message import Message
from app.models.user import User
from app.schemas.chat import (
    ChatHistoryResponse,
    ChatMessageResponse,
    ChatSendRequest,
    ChatSendResponse,
    ConversationResponse,
)
from app.services.chat import ChatService
from app.services.memory.commands import MemoryCommandResult, handle_memory_command

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

# Type aliases
CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


@router.post("/send", response_model=ChatSendResponse)
async def send_message(
    request: ChatSendRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> ChatSendResponse:
    """Send message to Raghvi.

    Raghvi will:
    1. Retrieve your relevant memories for context
    2. Include them in the conversation
    3. Respond with personalized advice
    """
    # Extract user_id before try block (avoid lazy-load issues)
    user_id = str(current_user.id)

    if not request.content.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Message cannot be empty",
        )

    try:
        result = await ChatService.send_message(
            user_id=user_id,
            user_message_content=request.content,
            session=session,
        )

        return ChatSendResponse(**result)

    except ValueError as e:
        logger.error(f"Chat validation error for user {user_id}: {e}")
        from app.services.ai.prompt import get_error_response

        return ChatSendResponse(
            user_message=request.content,
            assistant_message=get_error_response(),
            tokens_used=0,
        )

    except Exception as e:
        logger.error(f"Chat error for user {user_id}: {e}")
        await session.rollback()
        from app.services.ai.prompt import get_error_response

        return ChatSendResponse(
            user_message=request.content,
            assistant_message=get_error_response(),
            tokens_used=0,
        )


@router.post("/send-with-voice")
async def send_message_with_voice(
    request: ChatSendRequest,
    current_user: CurrentUser,
    session: DbSession,
    language: str = "en",
) -> dict:
    """
    Send message to Raghvi and get response with voice audio.

    This endpoint:
    1. Gets Raghvi's text response (same as /send)
    2. Synthesizes the response to audio
    3. Returns both text and audio (base64)

    Perfect for mobile apps and voice-enabled interfaces!
    """
    import base64

    # Extract user_id before try block
    user_id = str(current_user.id)

    if not request.content.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Message cannot be empty",
        )

    try:
        # Get Raghvi's text response
        result = await ChatService.send_message(
            user_id=user_id,
            user_message_content=request.content,
            session=session,
        )

        # Synthesize the response to audio
        from app.services.voice.providers.base import VoiceSynthesisRequest
        from app.services.voice.voice_adapter_builder import get_voice_adapter
        from app.services.voice.voice_service import VoiceService

        # Get voice adapter with multi-provider fallback
        adapter = get_voice_adapter()

        # Get user's default voice or use system default
        voices = await VoiceService.get_user_voices(current_user.id, session)
        default_voices = [v for v in voices if v.is_default]

        # Default fallback voice for multilingual providers (Swara Indian Neural)
        voice_id = default_voices[0].voice_id if default_voices else "hi-IN-SwaraNeural"

        # Cleanse and normalize conversational response for smooth prosody
        from app.services.voice.text_normalizer import clean_text_for_speech

        raw_text = result.get("voice_text") or result.get("assistant_message") or ""
        is_hindi = language.lower().startswith("hi") or any(
            "\u0900" <= ch <= "\u097f" for ch in raw_text
        )
        cleaned_text = clean_text_for_speech(raw_text, is_hindi=is_hindi)
        if not cleaned_text.strip():
            cleaned_text = "जी, समझ गई।" if is_hindi else "I understand."

        # Create synthesis request using the phonetic voice_text and emotion
        synthesis_request = VoiceSynthesisRequest(
            text=cleaned_text,
            voice_id=voice_id,
            language=language,
            emotion=result.get("emotion"),
        )

        logger.info(f"Synthesizing Raghvi's response for user {user_id}")

        # Synthesize speech with automatic fallback
        audio_response = await adapter.synthesize_speech(synthesis_request)

        # Encode audio to base64
        audio_base64 = base64.b64encode(audio_response.audio_data).decode("utf-8")

        return {
            "user_message": result["user_message"],
            "assistant_message": result["assistant_message"],
            "tokens_used": result["tokens_used"],
            "action_proposal": result.get("action_proposal"),
            "audio": {
                "data_base64": audio_base64,
                "format": audio_response.audio_format,
                "sample_rate": 44100,
                "provider": "voice_synthesis",
                "duration_estimate": len(result["assistant_message"]) / 10,
            },
        }

    except ValueError as e:
        logger.error(f"Chat validation error for user {user_id}: {e}")
        from app.services.ai.prompt import get_error_response

        error_message = get_error_response()

        # Try to synthesize the error message
        audio_payload = None
        try:
            from app.services.voice.providers.base import VoiceSynthesisRequest
            from app.services.voice.text_normalizer import clean_text_for_speech
            from app.services.voice.voice_adapter_builder import get_voice_adapter

            adapter = get_voice_adapter()
            voice_id = "hi-IN-SwaraNeural"

            is_hindi = language.lower().startswith("hi") or any(
                "\u0900" <= ch <= "\u097f" for ch in error_message
            )
            cleaned_error = clean_text_for_speech(error_message, is_hindi=is_hindi)
            if not cleaned_error.strip():
                cleaned_error = "जी, समझ गई।" if is_hindi else "I understand."

            synthesis_request = VoiceSynthesisRequest(
                text=cleaned_error,
                voice_id=voice_id,
                language=language,
                emotion="empathetic",
            )
            audio_response = await adapter.synthesize_speech(synthesis_request)
            audio_base64 = base64.b64encode(audio_response.audio_data).decode("utf-8")
            audio_payload = {
                "data_base64": audio_base64,
                "format": audio_response.audio_format,
                "sample_rate": 44100,
                "provider": "voice_synthesis",
                "duration_estimate": len(error_message) / 10,
            }
        except Exception as synthesis_err:
            logger.error(f"Failed to synthesize friendly error voice response: {synthesis_err}")

        return {
            "user_message": request.content,
            "assistant_message": error_message,
            "tokens_used": 0,
            "audio": audio_payload,
        }

    except Exception as e:
        logger.error(f"Chat with voice error for user {user_id}: {e}", exc_info=True)
        await session.rollback()
        from app.services.ai.prompt import get_error_response

        error_message = get_error_response()

        # Try to synthesize the error message
        audio_payload = None
        try:
            from app.services.voice.providers.base import VoiceSynthesisRequest
            from app.services.voice.text_normalizer import clean_text_for_speech
            from app.services.voice.voice_adapter_builder import get_voice_adapter

            adapter = get_voice_adapter()
            voice_id = "hi-IN-SwaraNeural"

            is_hindi = language.lower().startswith("hi") or any(
                "\u0900" <= ch <= "\u097f" for ch in error_message
            )
            cleaned_error = clean_text_for_speech(error_message, is_hindi=is_hindi)
            if not cleaned_error.strip():
                cleaned_error = "जी, समझ गई।" if is_hindi else "I understand."

            synthesis_request = VoiceSynthesisRequest(
                text=cleaned_error,
                voice_id=voice_id,
                language=language,
                emotion="empathetic",
            )
            audio_response = await adapter.synthesize_speech(synthesis_request)
            audio_base64 = base64.b64encode(audio_response.audio_data).decode("utf-8")
            audio_payload = {
                "data_base64": audio_base64,
                "format": audio_response.audio_format,
                "sample_rate": 44100,
                "provider": "voice_synthesis",
                "duration_estimate": len(error_message) / 10,
            }
        except Exception as synthesis_err:
            logger.error(f"Failed to synthesize friendly error voice response: {synthesis_err}")

        return {
            "user_message": request.content,
            "assistant_message": error_message,
            "tokens_used": 0,
            "audio": audio_payload,
        }


@router.get("/", response_model=ConversationResponse)
async def get_conversation(
    current_user: CurrentUser,
    session: DbSession,
) -> ConversationResponse:
    """Get current conversation metadata.

    Protected endpoint (requires valid JWT token).

    Args:
        current_user: Current authenticated user
        session: Database session

    Returns:
        ConversationResponse with conversation metadata
    """
    try:
        conversation = await ChatService.get_or_create_conversation(current_user.id, session)
        message_count = await ChatService.get_conversation_message_count(conversation.id, session)

        return ConversationResponse(
            id=str(conversation.id),
            user_id=str(conversation.user_id),
            title=conversation.title,
            created_at=conversation.created_at.isoformat(),
            updated_at=conversation.updated_at.isoformat(),
            message_count=message_count,
        )
    except Exception as e:
        logger.error(f"Failed to get conversation: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load conversation",
        ) from e


@router.get("/history", response_model=ChatHistoryResponse)
async def get_chat_history(
    current_user: CurrentUser,
    session: DbSession,
    limit: int = 20,
    offset: int = 0,
) -> ChatHistoryResponse:
    """Get conversation history (paginated, newest first).

    Protected endpoint (requires valid JWT token).
    Returns messages in reverse chronological order (newest first).

    Args:
        limit: Max messages per page (default 20, max 100)
        offset: Pagination offset (default 0)
        current_user: Current authenticated user
        session: Database session

    Returns:
        ChatHistoryResponse with messages, total count, has_more flag
    """
    user_id = current_user.id

    try:
        # Validate pagination params
        limit = min(limit, 100)  # Cap at 100 to prevent abuse
        if limit < 1:
            limit = 20
        if offset < 0:
            offset = 0

        # Get user's conversation
        conversation = await ChatService.get_or_create_conversation(current_user.id, session)

        # Get total message count
        total = await ChatService.get_conversation_message_count(conversation.id, session)

        # Get paginated messages (newest first)
        messages = await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc())
            .offset(offset)
            .limit(limit)
        )

        # Convert to response format
        message_list = [
            ChatMessageResponse(
                id=str(msg.id),
                role=msg.role,
                content=msg.content,
                tokens_used=msg.tokens_used,
                created_at=msg.created_at.isoformat(),
            )
            for msg in messages.all()
        ]

        # Reverse to get chronological order for client
        message_list.reverse()

        # Calculate has_more
        has_more = (offset + limit) < total

        logger.info(
            f"Retrieved {len(message_list)} messages for user {user_id} "
            f"(total: {total}, offset: {offset})"
        )

        return ChatHistoryResponse(
            messages=message_list,
            total=total,
            has_more=has_more,
        )

    except Exception as e:
        logger.error(f"Failed to load chat history for user {user_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to load chat history",
        ) from e


@router.delete("/history", status_code=status.HTTP_204_NO_CONTENT)
async def clear_chat_history(
    current_user: CurrentUser,
    session: DbSession,
) -> None:
    """Clear all chat messages in the user's active conversation."""
    from sqlalchemy import delete

    conversation = await ChatService.get_or_create_conversation(current_user.id, session)
    await session.execute(delete(Message).where(Message.conversation_id == conversation.id))
    await session.commit()


class LiveGeminiVoiceRequest(BaseModel):
    message: str
    mode: str = "chat"  # "chat" (talk with Raghvi) or "translate" (transliterate input)
    history: list[dict[str, str]] = []
    # A client-supplied voice "sidecar_url" used to be accepted here; the server would POST
    # to any URL it was given. Only the configured endpoint is used now; extra fields are
    # ignored for older app versions.
    speed: float = 1.0


# Same history window as POST /chat/send, so voice and text Raghvi remember the same things.
LIVE_HISTORY_LIMIT = 15
# Room for the Devanagari voice text and the chat text: Hindi takes many tokens, and a
# reply cut at the limit is shown and spoken half-finished.
LIVE_MAX_TOKENS = 2000
LIVE_REPLY_FAILED = "I couldn't think of a reply just now. Please try again in a moment."


async def _live_reply(messages: list[dict[str, str]], system_prompt: str) -> str:
    """Raghvi's reply for a live turn: Gemini first, then the same provider failover chain
    as POST /chat/send. Raises AIProviderFailureError/AIConfigurationError if all fail;
    never substitutes a canned line, which would read as Raghvi forgetting everything."""
    from app.services.ai.client import get_ai_client
    from app.services.ai.providers.gemini import GeminiAdapter

    try:
        reply, _ = await GeminiAdapter().send_message(
            messages=messages,
            system_prompt=system_prompt,
            max_tokens=LIVE_MAX_TOKENS,
            temperature=0.7,
        )
        if reply and reply.strip():
            return reply
        logger.warning("Live Gemini returned an empty reply; failing over")
    except Exception as e:
        logger.warning(f"Live Gemini call failed, failing over: {e}")
    reply, _tokens, provider = await get_ai_client().send_message(
        messages=messages, system_prompt=system_prompt, max_tokens=LIVE_MAX_TOKENS, temperature=0.7
    )
    logger.info(f"Live reply served by fallback provider {provider}")
    return reply


async def _lookup_status(msg: str, user_id: str, session: AsyncSession) -> str | None:
    """What Raghvi is about to look at ("Checking your mail"), or None
    when nothing slow is looked up. Parsers only, in the same order as
    _resolve_comm_context; no network calls."""
    from app.services.calendar_commands import parse_calendar_command
    from app.services.command_text import command_text_for
    from app.services.communication_service import CommunicationService
    from app.services.device_commands import parse_device_command
    from app.services.whatsapp_commands import parse_whatsapp_command

    text = await command_text_for(msg, user_id, session)
    if parse_device_command(text):
        return None
    if parse_calendar_command(text):
        return "Checking your calendar"
    if parse_whatsapp_command(text):
        return None
    intent = CommunicationService.parse_communication_intent(text)
    if intent and intent.get("type") in ("check_email", "reply_email"):
        return "Checking your mail"
    if intent and intent.get("type") == "schedule_meeting":
        return "Checking your calendar"
    return None


async def _resolve_comm_context(
    msg: str,
    user_id: str,
    current_user: User,
    session: AsyncSession,
) -> tuple[str | None, dict | None]:
    """Detect an email/WhatsApp/meeting intent in the message and gather context.

    Returns (communication_context, action_proposal_dict); (None, None) when the
    message is not a communication command or the lookup fails.
    """
    from app.services.command_text import command_text_for
    from app.services.communication_service import CommunicationService
    from app.services.device_commands import parse_device_command

    # A short answer to Raghvi's question ("subah", "kal 4 baje") completes the request.
    msg = await command_text_for(msg, user_id, session)

    # Alarms/timers run on the phone (Clock app); the app executes the device action.
    device_command = parse_device_command(msg)
    if device_command:
        return device_command.prompt_context(), device_command.action_dict()

    from app.services.calendar_commands import (
        CALENDAR_LOOKUP_FAILED,
        parse_calendar_command,
        resolve_calendar_command,
    )

    calendar_command = parse_calendar_command(msg)
    if calendar_command:
        try:
            return await resolve_calendar_command(calendar_command, user_id, session)
        except Exception:
            logger.exception("Calendar lookup failed in live voice")
            return CALENDAR_LOOKUP_FAILED, None

    from app.services.whatsapp_commands import parse_whatsapp_command, resolve_whatsapp_command

    whatsapp_command = parse_whatsapp_command(msg)
    if whatsapp_command:
        try:
            return await resolve_whatsapp_command(whatsapp_command, user_id, session)
        except Exception as e:
            logger.warning(f"WhatsApp lookup failed in live voice: {e}")
            return (
                "[WHATSAPP: LOOKUP FAILED] Tell the user you couldn't check WhatsApp "
                "messages right now. Do not guess or claim anything was sent.",
                None,
            )

    comm_intent = CommunicationService.parse_communication_intent(msg)
    if not comm_intent:
        return None, None

    from app.services.account_status import (
        COMMUNICATION_LOOKUP_FAILED,
        EMAIL_NOT_CONNECTED,
        has_email_account,
    )

    comm_context: str | None = None
    action_proposal_dict: dict | None = None
    db_sess = session
    u_id = user_id
    try:
        itype = comm_intent.get("type")
        if itype in ("check_email", "reply_email") and not await has_email_account(u_id, db_sess):
            # Without a connected account, "no emails" would be a guess, not a fact.
            comm_context = EMAIL_NOT_CONNECTED
        elif itype == "check_email":
            from app.services.calendar_service import user_timezone
            from app.services.email_lookup import check_email_context

            comm_context = await check_email_context(
                comm_intent, u_id, db_sess, user_timezone(current_user)
            )

        elif itype == "reply_email":
            emails = await CommunicationService.get_emails(user_id=u_id, limit=1, session=db_sess)
            if emails:
                target = emails[0]
                thread = await CommunicationService.get_email_thread(
                    user_id=u_id, email_id=target.id, session=db_sess
                )
                draft = CommunicationService.draft_human_email_reply(
                    target_email=target,
                    thread=thread,
                    user_instructions=comm_intent.get("query"),
                )
                comm_context = f"Prepared email reply to {target.sender_name}: '{draft}'"
                action_proposal_dict = {
                    "action_type": "draft_email",
                    "parameters": {
                        "recipient": target.sender,
                        "subject": f"Re: {target.subject}",
                        "body": draft,
                    },
                    "description": f"Reply to {target.sender_name}",
                }

        elif itype == "schedule_meeting":
            from app.services.calendar_service import user_timezone

            comm_context, action_proposal_dict = await CommunicationService.propose_meeting(
                comm_intent, u_id, db_sess, user_timezone(current_user)
            )
    except Exception:
        logger.exception("Error checking communication context in live voice")
        # Tell the reply it failed, so it can't fill the gap with a guess.
        return COMMUNICATION_LOOKUP_FAILED, None

    return comm_context, action_proposal_dict


async def _enqueue_extraction(
    session: AsyncSession, user_id: str, msg: str, memory_result: MemoryCommandResult | None
) -> None:
    """Queue memory and task extraction for a live turn, as POST /chat/send does.

    Live voice is the app's default chat mode, and it used to save nothing the user
    said. A handled remember/forget request is not re-extracted.
    """
    from app.services.background_jobs import JobQueue

    payload = {"user_id": str(user_id), "message": msg}
    if memory_result is None:
        await JobQueue.enqueue(session, "extract_memories", payload)
    await JobQueue.enqueue(session, "extract_tasks", payload)


async def _build_live_system_prompt(
    mode: str,
    msg: str,
    user_id: str,
    comm_context: str | None,
    session: AsyncSession,
    memory_status: str | None = None,
) -> str:
    """Assemble the system prompt for a live voice turn (persona, or translate mode)."""
    if mode == "translate":
        return (
            "You are an expert Hindi translator and transliterator. "
            "Convert the user's input into natural Hindi in pure Devanagari script (देवनागरी). "
            "Return ONLY the Devanagari Hindi text with no English words, quotes, or markdown."
        )

    # Use the SAME rich persona prompt as text chat so the voice/wake Raghvi is the
    # exact same warm companion who knows her identity (father Vishal, never an "AI"),
    # instead of a separate, formal, identity-less bot.
    from app.services.ai.prompt import build_system_prompt
    from app.services.memory.retrieval import get_retriever
    from app.services.memory.service import MemoryService
    from app.services.task_service import TaskService

    try:
        # Load THIS user's relevant memories + active tasks (parity with /chat/send)
        # so Raghvi stays personal and in-character instead of generic.
        retriever = get_retriever(top_k=9)
        relevant_memories = await retriever.retrieve(
            user_id=user_id,
            query=msg,
            session=session,
        )
        for _memory in relevant_memories:
            if _memory.is_encrypted:
                _memory.content = MemoryService.readable_content(_memory)
                session.expunge(_memory)
        active_tasks = await TaskService.get_active_tasks(user_id=user_id, session=session)
        return await build_system_prompt(
            user_memories=relevant_memories,
            session=session,
            user_tasks=active_tasks,
            communication_context=comm_context,
            memory_status=memory_status,
        )
    except Exception as e:
        logger.warning(f"Falling back to basic voice persona prompt: {e}")
        system_prompt = (
            "You are Raghavi — the user's warm, caring best friend and companion, "
            "never an AI or assistant. Your father Vishal created you. Reply casually and "
            "warmly in 1-2 short sentences, in natural Devanagari Hindi (देवनागरी), like a "
            "close friend — not formal. Use <emotion>, <voice_text> and <chat_text> tags."
        )
        if comm_context:
            system_prompt += f"\n\nContext to mention warmly:\n{comm_context}"
        if memory_status:
            system_prompt += f"\n\n{memory_status}"
        return system_prompt


@router.post("/live-gemini-voice")
async def live_gemini_voice(
    request: LiveGeminiVoiceRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> dict:
    """Live conversational Gemini chat with zero-shot voice synthesis.

    Authenticated: runs as the signed-in user, so Raghvi loads that user's memories,
    conversation history and voice preferences, and persists her reply — exactly like
    POST /chat/send — while keeping the IndicF5 cloned-voice synthesis.

    Translates & responds to Hinglish/English intelligently without static mapping.
    """
    import base64

    import httpx

    from app.core.config import get_settings
    from app.services.ai.errors import AIConfigurationError, AIProviderFailureError
    from app.services.voice.text_normalizer import clean_text_for_speech

    msg = request.message.strip()
    if not msg:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Message cannot be empty",
        )

    user_id = str(current_user.id)
    settings = get_settings()
    sidecar_url = (settings.indicf5_endpoint_url or "").rstrip("/")

    memory_result = None
    if request.mode != "translate":
        comm_context, action_proposal_dict = await _resolve_comm_context(
            msg, user_id, current_user, session
        )
        memory_result = await handle_memory_command(user_id, msg, session)
    else:
        comm_context, action_proposal_dict = None, None

    system_prompt = await _build_live_system_prompt(
        request.mode,
        msg,
        user_id,
        comm_context,
        session,
        memory_status=memory_result.prompt_context() if memory_result else None,
    )

    # Build the LLM context. For a real chat turn, use the user's persisted conversation
    # history (so it survives app restarts) and remember the conversation to persist this
    # turn below. Translate mode is stateless and keeps the client-supplied history.
    conversation = None
    if request.mode != "translate":
        conversation = await ChatService.get_or_create_conversation(current_user.id, session)
        recent = await ChatService.get_recent_messages(
            conversation.id, limit=LIVE_HISTORY_LIMIT, session=session
        )
        messages = [{"role": m["role"], "content": m["content"]} for m in recent]
    else:
        messages = list(request.history)
    messages.append({"role": "user", "content": msg})

    try:
        reply_text = await _live_reply(messages, system_prompt)
    except (AIProviderFailureError, AIConfigurationError) as e:
        # Say so instead of inventing a reply; nothing is stored for this turn.
        logger.error(f"Live reply failed on every provider: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=LIVE_REPLY_FAILED
        ) from e

    # The persona prompt replies in <emotion>/<voice_text>/<chat_text>; pull out the
    # spoken (Devanagari) part for TTS and the chat part for display.
    if request.mode != "translate":
        from app.services.ai.reply_tags import split_persona_reply

        parts = split_persona_reply(reply_text)
        spoken_source, reply_text = parts.spoken, parts.display
    else:
        spoken_source = reply_text

    # Persist this turn so it appears in /chat/history and future turns have context
    # (parity with POST /chat/send). Translate mode stays stateless.
    if request.mode != "translate" and conversation is not None:
        session.add(
            Message(conversation_id=conversation.id, role="user", content=msg, tokens_used=None)
        )
        session.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=reply_text,
                tokens_used=None,
            )
        )
        await _enqueue_extraction(session, user_id, msg, memory_result)
        await session.commit()

    cleaned_speech_text = clean_text_for_speech(spoken_source, is_hindi=True)

    audio_base64 = None
    synthesized_via: str | None = None
    if sidecar_url:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                res = await client.post(
                    f"{sidecar_url}/synthesize",
                    json={
                        "text": cleaned_speech_text,
                        "language": "hi",
                        "speed": request.speed,
                    },
                )
                if res.status_code == 200:
                    audio_base64 = base64.b64encode(res.content).decode("utf-8")
                    synthesized_via = "indicf5"
                else:
                    logger.warning(f"Sidecar returned status {res.status_code}: {res.text}")
        except Exception as e:
            logger.warning(f"Voice synthesis via sidecar failed: {e}")

    # Fallback: if the IndicF5 cloned-voice sidecar is unavailable or failed, synthesize with
    # the server-side voice adapter so Raghvi still speaks naturally instead of dropping to
    # robotic on-device TTS. Paid/subscribed users get the premium ElevenLabs cloned voice;
    # free users get edge_tts (free, no GPU).
    if audio_base64 is None and request.mode != "translate" and cleaned_speech_text.strip():
        try:
            from app.services.subscription_service import SubscriptionService
            from app.services.voice.providers.base import VoiceSynthesisRequest
            from app.services.voice.voice_adapter_builder import (
                build_tiered_voice_adapter,
                voice_id_for_tier,
            )

            # Trial users get the premium voice too; gating is relaxed to premium access
            # (paid subscription OR unexpired free trial).
            is_premium = await SubscriptionService.has_premium_access(current_user, session)
            voice_adapter = build_tiered_voice_adapter(is_premium)
            synthesis_request = VoiceSynthesisRequest(
                text=cleaned_speech_text,
                voice_id=voice_id_for_tier(is_premium),
                language="hi",
                speed=request.speed,
            )
            audio_response = await voice_adapter.synthesize_speech(synthesis_request)
            if audio_response and audio_response.audio_data:
                audio_base64 = base64.b64encode(audio_response.audio_data).decode("utf-8")
                synthesized_via = "elevenlabs" if is_premium else "edge_tts"
        except Exception as e:
            logger.warning(f"Voice adapter fallback synthesis failed: {e}")

    user_voice_prefs: dict = {}
    try:
        if current_user.preferences:
            user_voice_prefs = current_user.preferences.get("voice_settings", {})
    except Exception as e:
        logger.debug(f"Could not load voice preferences: {e}")

    custom_voice = user_voice_prefs.get("custom_voice_name")
    is_custom = user_voice_prefs.get("selected_voice_id") == "custom"
    if synthesized_via == "elevenlabs":
        provider_label = "Raghvi Voice (Premium)"
    elif synthesized_via == "edge_tts":
        provider_label = "Raghvi Voice"
    elif is_custom and custom_voice:
        provider_label = f"IndicF5 Cloned Voice ({custom_voice})"
    else:
        provider_label = "Gemini Live + IndicF5 GPU Cloned Voice"

    return {
        "user_message": msg,
        "assistant_message": reply_text,
        "hindi_text": cleaned_speech_text,
        "audio_base64": audio_base64,
        "provider": provider_label,
        "action_proposal": action_proposal_dict,
    }


@router.post("/live-gemini-voice/stream")
async def live_gemini_voice_stream(
    request: LiveGeminiVoiceRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> StreamingResponse:
    """Streaming version of live voice: Raghvi speaks as her reply loads.

    Server-Sent Events are emitted as the Gemini reply streams in. Each complete
    spoken sentence is synthesized to audio and pushed immediately, so the client
    can start playing the first sentence long before the full reply is ready.

    Events (``event:`` / JSON ``data:``):
      - ``meta``  {"user_message"}
      - ``status`` {"text"} — "Checking your mail" while she looks something up
      - ``audio`` {"seq", "text", "audio_base64"|null, "provider"} — one for the whole reply
      - ``done``  {"assistant_message", "hindi_text", "action_proposal", "provider"}
      - ``error`` {"detail"}
    """
    import base64
    import json

    from app.services.ai.errors import AIConfigurationError, AIProviderFailureError
    from app.services.ai.providers.gemini import GeminiAdapter
    from app.services.subscription_service import SubscriptionService
    from app.services.voice.providers.base import VoiceSynthesisRequest
    from app.services.voice.spoken_stream import SpokenSentenceStreamer
    from app.services.voice.text_normalizer import clean_text_for_speech
    from app.services.voice.voice_adapter_builder import (
        build_tiered_voice_adapter,
        voice_id_for_tier,
    )

    msg = request.message.strip()
    if not msg:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Message cannot be empty",
        )

    user_id = str(current_user.id)
    is_translate = request.mode == "translate"

    async def prepare_turn():
        """(action_proposal, memory_result, system_prompt) for this turn."""
        memory = None
        if not is_translate:
            comm_context, proposal = await _resolve_comm_context(
                msg, user_id, current_user, session
            )
            memory = await handle_memory_command(user_id, msg, session)
        else:
            comm_context, proposal = None, None
        prompt = await _build_live_system_prompt(
            request.mode,
            msg,
            user_id,
            comm_context,
            session,
            memory_status=memory.prompt_context() if memory else None,
        )
        return proposal, memory, prompt

    # When Raghvi has to look something up first (mail, calendar), the stream opens at
    # once with a status event so the app shows what she is doing while she looks.
    # Otherwise context + prompt are resolved up front, so any failure is a normal HTTP
    # error (not a half-open event stream).
    lookup_status = None if is_translate else await _lookup_status(msg, user_id, session)
    if lookup_status is None:
        action_proposal_dict, memory_result, system_prompt = await prepare_turn()
    else:
        action_proposal_dict, memory_result, system_prompt = None, None, ""

    conversation = None
    if not is_translate:
        conversation = await ChatService.get_or_create_conversation(current_user.id, session)
        recent = await ChatService.get_recent_messages(
            conversation.id, limit=LIVE_HISTORY_LIMIT, session=session
        )
        messages = [{"role": m["role"], "content": m["content"]} for m in recent]
    else:
        messages = list(request.history)
    messages.append({"role": "user", "content": msg})

    # Decide the voice tier once; reuse the same adapter for every sentence.
    is_premium = await SubscriptionService.has_premium_access(current_user, session)
    voice_adapter = build_tiered_voice_adapter(is_premium)
    voice_id = voice_id_for_tier(is_premium)
    provider_label = "Raghvi Voice (Premium)" if is_premium else "Raghvi Voice"

    adapter = GeminiAdapter()

    def _sse(event: str, payload: dict) -> str:
        return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    async def event_generator():
        nonlocal action_proposal_dict, memory_result, system_prompt
        yield _sse("meta", {"user_message": msg})
        if lookup_status is not None:
            yield _sse("status", {"text": lookup_status})
            try:
                action_proposal_dict, memory_result, system_prompt = await prepare_turn()
            except Exception:
                logger.exception("Live turn lookup failed")
                # A memory command may already have run: the app must not resend it.
                yield _sse("error", {"detail": LIVE_REPLY_FAILED, "retryable": False})
                return

        streamer = SpokenSentenceStreamer(use_tags=not is_translate)

        async def synth(text: str) -> str | None:
            cleaned = clean_text_for_speech(text, is_hindi=True)
            if not cleaned.strip():
                return None
            try:
                resp = await voice_adapter.synthesize_speech(
                    VoiceSynthesisRequest(
                        text=cleaned,
                        voice_id=voice_id,
                        language="hi",
                        speed=request.speed,
                    )
                )
                if resp and resp.audio_data:
                    return base64.b64encode(resp.audio_data).decode("utf-8")
            except Exception as e:
                logger.warning(f"Live voice synthesis failed: {e}")
            return None

        stream_failed = False
        try:
            async for delta in adapter.send_message_stream(
                messages=messages,
                system_prompt=system_prompt,
                max_tokens=LIVE_MAX_TOKENS,
                temperature=0.7,
            ):
                streamer.feed(delta)
        except Exception as e:
            logger.error(f"Live Gemini stream failed: {e}")
            stream_failed = True

        if not streamer.raw.strip():
            # Nothing streamed: get the whole reply from the provider failover chain.
            try:
                streamer.feed(await _live_reply(messages, system_prompt))
            except (AIProviderFailureError, AIConfigurationError) as e:
                logger.error(f"Live reply failed on every provider: {e}")
                # The request's side effects already ran, so the app must not resend it.
                yield _sse("error", {"detail": LIVE_REPLY_FAILED, "retryable": False})
                return
        elif stream_failed:
            logger.warning("Live stream broke mid-reply; keeping the part that arrived")

        raw = streamer.raw
        if is_translate:
            display_text = raw.strip()
            spoken_source = raw.strip()
        else:
            from app.services.ai.reply_tags import split_persona_reply

            # Tolerates a reply cut short before its closing tags: never shows raw tags.
            parts = split_persona_reply(raw)
            spoken_source, display_text = parts.spoken, parts.display

        # Smooth, single-call synthesis: speak the whole reply in one shot so the
        # voice flows naturally instead of pausing/resetting between sentences.
        audio_b64 = await synth(spoken_source)
        yield _sse(
            "audio",
            {
                "seq": 0,
                "text": spoken_source,
                "audio_base64": audio_b64,
                "provider": provider_label,
            },
        )

        # Persist the turn (parity with the non-streaming endpoint).
        if not is_translate and conversation is not None and display_text:
            session.add(
                Message(conversation_id=conversation.id, role="user", content=msg, tokens_used=None)
            )
            session.add(
                Message(
                    conversation_id=conversation.id,
                    role="assistant",
                    content=display_text,
                    tokens_used=None,
                )
            )
            await _enqueue_extraction(session, user_id, msg, memory_result)
            await session.commit()

        yield _sse(
            "done",
            {
                "assistant_message": display_text,
                "hindi_text": clean_text_for_speech(spoken_source, is_hindi=True),
                "action_proposal": action_proposal_dict,
                "provider": provider_label,
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
