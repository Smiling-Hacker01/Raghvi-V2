"""Chat endpoints."""

import logging
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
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
    sidecar_url: str | None = None
    speed: float = 1.0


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
    from app.services.ai.providers.gemini import GeminiAdapter
    from app.services.voice.text_normalizer import clean_text_for_speech

    msg = request.message.strip()
    if not msg:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Message cannot be empty",
        )

    user_id = str(current_user.id)
    settings = get_settings()
    sidecar_url = (request.sidecar_url or settings.indicf5_endpoint_url or "").rstrip("/")

    adapter = GeminiAdapter()

    comm_context = None
    action_proposal_dict = None

    if request.mode != "translate":
        from app.services.communication_service import CommunicationService

        comm_intent = CommunicationService.parse_communication_intent(msg)
        if comm_intent:
            try:
                if current_user:
                    db_sess = session
                    u_id = user_id
                    user = current_user
                    if user:
                        itype = comm_intent.get("type")
                        if itype == "check_email":
                            acc_label = comm_intent.get("account_label")
                            emails = await CommunicationService.get_emails(
                                user_id=u_id,
                                sender_query=comm_intent.get("sender"),
                                account_label_query=acc_label,
                                unread_only=comm_intent.get("unread_only", False),
                                limit=4,
                                session=db_sess,
                            )
                            if emails:
                                summary_items = [
                                    f"From: {e.sender_name}, Subject: '{e.subject}'" for e in emails
                                ]
                                comm_context = f"User has {len(emails)} emails:\n" + "\n".join(
                                    summary_items
                                )
                            else:
                                comm_context = "No new or unread emails found."

                        elif itype == "reply_email":
                            emails = await CommunicationService.get_emails(
                                user_id=u_id, limit=1, session=db_sess
                            )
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
                                comm_context = (
                                    f"Prepared email reply to {target.sender_name}: '{draft}'"
                                )
                                action_proposal_dict = {
                                    "action_type": "draft_email",
                                    "parameters": {
                                        "recipient": target.sender,
                                        "subject": f"Re: {target.subject}",
                                        "body": draft,
                                    },
                                    "description": f"Reply to {target.sender_name}",
                                }

                        elif itype == "check_whatsapp":
                            sender = comm_intent.get("sender")
                            msgs = await CommunicationService.get_whatsapp_messages(
                                user_id=u_id, sender_name=sender, limit=4, session=db_sess
                            )
                            if msgs:
                                m_list = [f"{m.sender_name}: '{m.body}'" for m in msgs]
                                comm_context = "Recent WhatsApp messages:\n" + "\n".join(m_list)
                            else:
                                comm_context = (
                                    f"No new WhatsApp messages from {sender or 'contacts'}."
                                )

                        elif itype == "reply_whatsapp":
                            sender = comm_intent.get("sender") or "Contact"
                            msgs = await CommunicationService.get_whatsapp_messages(
                                user_id=u_id, sender_name=sender, limit=5, session=db_sess
                            )
                            fallback_reply = (
                                comm_intent.get("instructions") or "Haan main pahuch raha hoon."
                            )
                            draft = (
                                CommunicationService.draft_human_whatsapp_reply(
                                    recent_messages=msgs,
                                    user_instructions=comm_intent.get("instructions"),
                                )
                                if msgs
                                else fallback_reply
                            )
                            recipient = msgs[0].sender if msgs else sender
                            comm_context = f"Drafted WhatsApp reply to {sender}: '{draft}'"
                            action_proposal_dict = {
                                "action_type": "send_whatsapp_message",
                                "parameters": {
                                    "recipient": recipient,
                                    "message": draft,
                                },
                                "description": f"Send WhatsApp message to {sender}",
                            }

                        elif itype == "schedule_meeting":
                            proposal = await CommunicationService.schedule_meeting_action(
                                user_id=u_id,
                                title=comm_intent.get("title", "Meeting with Raghvi"),
                                date=comm_intent.get("date", "tomorrow"),
                                start_time=comm_intent.get("time", "11:00 AM"),
                                attendees=comm_intent.get("attendees", []),
                                session=db_sess,
                            )
                            params = proposal.parameters or {}
                            meet_link = params.get("meet_link")
                            comm_context = (
                                f"Scheduled Google Meet: '{proposal.description}' "
                                f"with link {meet_link}."
                            )
                            action_proposal_dict = {
                                "proposal_id": str(proposal.id),
                                "action_type": "schedule_meeting",
                                "parameters": params,
                                "description": proposal.description,
                                "meet_link": meet_link,
                            }
            except Exception as e:
                logger.warning(f"Error checking communication context in live voice: {e}")

    if request.mode == "translate":
        system_prompt = (
            "You are an expert Hindi translator and transliterator. "
            "Convert the user's input into natural Hindi in pure Devanagari script (देवनागरी). "
            "Return ONLY the Devanagari Hindi text with no English words, quotes, or markdown."
        )
    else:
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
            system_prompt = await build_system_prompt(
                user_memories=relevant_memories,
                session=session,
                user_tasks=active_tasks,
                communication_context=comm_context,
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

    # Build the LLM context. For a real chat turn, use the user's persisted conversation
    # history (so it survives app restarts) and remember the conversation to persist this
    # turn below. Translate mode is stateless and keeps the client-supplied history.
    conversation = None
    if request.mode != "translate":
        conversation = await ChatService.get_or_create_conversation(current_user.id, session)
        recent = await ChatService.get_recent_messages(conversation.id, limit=10, session=session)
        messages = [{"role": m["role"], "content": m["content"]} for m in recent]
    else:
        messages = list(request.history)
    messages.append({"role": "user", "content": msg})

    try:
        reply_text, _ = await adapter.send_message(
            messages=messages,
            system_prompt=system_prompt,
            max_tokens=800,
            temperature=0.7,
        )
    except Exception as e:
        logger.error(f"Live Gemini API call failed: {e}")
        reply_text = "अरे यार! मैं राघवी हूँ... बोलो, क्या चल रहा है?"

    # The persona prompt replies in <emotion>/<voice_text>/<chat_text>; pull out the
    # spoken (Devanagari) part for TTS and the chat part for display.
    if request.mode != "translate":
        _flags = re.DOTALL | re.IGNORECASE
        _voice = re.search(r"<voice_text>(.*?)</voice_text>", reply_text, _flags)
        _chat = re.search(r"<chat_text>(.*?)</chat_text>", reply_text, _flags)
        spoken_source = _voice.group(1).strip() if _voice else reply_text
        reply_text = _chat.group(1).strip() if _chat else spoken_source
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
