"""Chat service - business logic for chat operations."""

import asyncio
import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import engine
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.ai.client import get_ai_client
from app.services.ai.prompt import build_system_prompt, get_error_response
from app.services.memory.extractor import MemoryExtractor
from app.services.memory.retrieval import get_retriever
from app.services.memory.service import MemoryService

logger = logging.getLogger(__name__)


class ChatService:
    """Service for chat operations."""

    @staticmethod
    async def get_or_create_conversation(user_id: UUID, session: AsyncSession) -> Conversation:
        """Get user's conversation or create new one (one per user).

        Args:
            user_id: User UUID
            session: Database session

        Returns:
            Conversation object
        """
        # Get existing conversation
        conversation = await session.scalar(
            select(Conversation).where(Conversation.user_id == user_id)
        )

        if conversation:
            return conversation

        # Try to create new conversation
        conversation = Conversation(user_id=user_id, title="Conversation")
        session.add(conversation)

        try:
            await session.commit()  # Persist so subsequent requests see the same conversation
            await session.refresh(conversation)
            logger.info(f"Created new conversation for user {user_id}")
            return conversation
        except IntegrityError:
            # Another request created it simultaneously — fetch it
            await session.rollback()
            conversation = await session.scalar(
                select(Conversation).where(Conversation.user_id == user_id)
            )
            logger.info(f"Conversation already exists for user {user_id}")
            return conversation

    @staticmethod
    async def get_recent_messages(
        conversation_id: UUID, limit: int = 20, session: AsyncSession = None
    ) -> list[dict[str, str]]:
        """Get recent messages from conversation (for LLM context).

        Args:
            conversation_id: Conversation UUID
            limit: Max messages to retrieve
            session: Database session (if None, creates new connection)

        Returns:
            List of message dicts {"role": "user"/"assistant", "content": "..."}
        """
        if session is None:
            async with AsyncSession(engine) as session:
                return await ChatService.get_recent_messages(conversation_id, limit, session)

        messages = await session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )

        # Reverse to get chronological order
        return [{"role": msg.role, "content": msg.content} for msg in reversed(messages.all())]

    @staticmethod
    async def get_conversation_message_count(conversation_id: UUID, session: AsyncSession) -> int:
        """Get total message count in conversation."""
        count = await session.scalar(
            select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
        )
        return count or 0

    @staticmethod
    async def send_message(
        user_id: str,
        user_message_content: str,
        session: AsyncSession,
        skip_background_extraction: bool = False,
    ) -> dict:
        """Send a message and get AI response with memory context.

        Flow (Optimized):
        1. Get or create conversation + retrieve memories in parallel
        2. Build system prompt with memory context (cached creator profile)
        3. Call LLM
        4. Store messages and extract memories in parallel
        5. Return response immediately (memory extraction happens async)

        Args:
            user_id: User's UUID
            user_message_content: Message content from user
            session: Database session
            skip_background_extraction: If True, don't extract memories (for testing)

        Returns:
            Dict with user_message, assistant_message, tokens_used

        Raises:
            ValueError: If content invalid
        """

        # Validate
        if not user_message_content or not user_message_content.strip():
            raise ValueError("Message cannot be empty")

        if len(user_message_content) > 5000:
            raise ValueError("Message exceeds maximum length")

        # Web research classification (external network/mock)
        from app.services.research import ResearchRequest, get_research_service
        from app.services.task_service import TaskService

        research_service = get_research_service()
        needs_search, search_query = research_service.classify_query(user_message_content)

        research_task = None
        if needs_search:
            research_task = asyncio.create_task(
                research_service.execute_research(
                    ResearchRequest(query=search_query, max_results=4)
                )
            )

        # Database session queries executed sequentially to maintain session safety
        conversation = await ChatService.get_or_create_conversation(user_id, session)

        # Work out what the message asks Raghvi to do, and do it, before the reply: an
        # explicit "remember ..." is committed before retrieval, and the reply can only
        # report what really happened (the context block) or offer a card to confirm.
        from app.services.calendar_service import timezone_for
        from app.services.turn_requests import carry_out, understand_turn

        timezone = await timezone_for(str(user_id), session)
        turn = await understand_turn(user_message_content, str(user_id), session, timezone)
        turn_outcome = await carry_out(turn, user_message_content, str(user_id), session, timezone)
        memory_result = turn_outcome.memory
        handled_now = turn_outcome.handled
        comm_context_str = turn_outcome.context
        action_proposal = turn_outcome.action

        retriever = get_retriever(top_k=9)
        relevant_memories = await retriever.retrieve(
            user_id=user_id,
            query=user_message_content,
            session=session,
        )

        # Decrypt any encrypted memories for prompt context, detaching them so the
        # plaintext is never written back to the database.
        for _memory in relevant_memories:
            if _memory.is_encrypted:
                _memory.content = MemoryService.readable_content(_memory)
                session.expunge(_memory)

        active_tasks = await TaskService.get_active_tasks(
            user_id=str(user_id),
            session=session,
        )

        research_resp = await research_task if research_task else None

        logger.info(
            f"Chat for user {user_id}: retrieved {len(relevant_memories)} memories, "
            f"{len(active_tasks)} active tasks, "
            f"research={bool(research_resp and research_resp.performed_search)}"
        )

        # OPTIMIZATION 2: Build system prompt (with memories, tasks, research & comms)
        system_prompt = await build_system_prompt(
            user_memories=relevant_memories,
            session=session,
            user_tasks=active_tasks,
            web_research_context=research_resp.synthesized_context if research_resp else None,
            communication_context=comm_context_str,
            memory_status=memory_result.prompt_context() if memory_result else None,
        )

        # Get recent message history for context window
        recent_messages = await ChatService.get_recent_messages(
            conversation.id,
            limit=15,
            session=session,
        )

        # Build messages list for LLM
        messages = []

        # Add recent conversation history
        for msg in recent_messages:
            messages.append(
                {
                    "role": msg["role"],
                    "content": msg["content"],
                }
            )

        # Add current user message
        messages.append(
            {
                "role": "user",
                "content": user_message_content,
            }
        )

        # Call LLM with context
        try:
            client = get_ai_client()
            raw_response_text, tokens_used, provider_used = await client.send_message(
                messages=messages,
                system_prompt=system_prompt,
            )

            logger.info(
                f"LLM response for user {user_id}: provider={provider_used}, tokens={tokens_used}"
            )

            # Parse XML-like structure for emotion, voice, and chat
            emotion = "neutral"
            voice_text = raw_response_text
            chat_text = raw_response_text

            from app.services.ai.reply_tags import split_persona_reply

            parts = split_persona_reply(raw_response_text)
            voice_text, chat_text = parts.spoken, parts.display
            if parts.emotion:
                emotion = parts.emotion

        except Exception as e:
            logger.error(f"LLM error for user {user_id}: {e}")
            chat_text = get_error_response()
            voice_text = chat_text
            emotion = "sad"
            tokens_used = 0

        # Store user message
        user_msg = Message(
            conversation_id=conversation.id,
            role="user",
            content=user_message_content,
            tokens_used=None,
        )
        session.add(user_msg)

        # Store assistant message
        assistant_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=chat_text,
            tokens_used=tokens_used,
        )
        session.add(assistant_msg)

        # OPTIMIZATION 3: Commit messages first to return response faster
        await session.commit()

        logger.info(
            f"Messages stored for conversation {conversation.id}: "
            f"user_msg={user_msg.id}, assistant_msg={assistant_msg.id}"
        )

        # OPTIMIZATION 4: Extract memories and tasks (async in production, sync in tests)
        from app.services.task_extractor import TaskExtractor

        if not skip_background_extraction:
            # Enqueue durable jobs — processed by the scheduler worker with retries,
            # so extraction survives restarts instead of being lost fire-and-forget.
            from app.services.background_jobs import JobQueue

            payload = {"user_id": str(user_id), "message": user_message_content}
            # A handled remember/forget request must not be re-extracted (it would be
            # saved again in different words, or re-saved right after being forgotten).
            if memory_result is None:
                await JobQueue.enqueue(session, "extract_memories", payload)
            if not handled_now:
                await JobQueue.enqueue(session, "extract_tasks", payload)
            await session.commit()
        else:
            # In tests: synchronous extraction
            if memory_result is None:
                try:
                    await MemoryExtractor.extract_and_save_memories(
                        user_id=user_id,
                        message=user_message_content,
                        session=session,
                    )
                    await session.commit()
                except Exception as e:
                    logger.warning(f"Memory extraction failed for user {user_id}: {e}")

            try:
                extracted = (
                    []
                    if handled_now
                    else await TaskExtractor.extract_tasks(
                        user_message=user_message_content,
                        session=session,
                    )
                )
                if extracted:
                    await TaskExtractor.create_tasks_from_extraction(
                        user_id=str(user_id),
                        extracted_tasks=extracted,
                        session=session,
                    )
            except Exception as e:
                logger.warning(f"Task extraction failed for user {user_id}: {e}")

        citations_data = [
            {
                "id": c.id,
                "title": c.title,
                "url": c.url,
                "snippet": c.snippet,
            }
            for c in (research_resp.citations if research_resp else [])
        ]

        return {
            "user_message": user_message_content,
            "assistant_message": chat_text,
            "voice_text": voice_text,
            "emotion": emotion,
            "tokens_used": tokens_used,
            "citations": citations_data,
            "action_proposal": action_proposal,
        }
