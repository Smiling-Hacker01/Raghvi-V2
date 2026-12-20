"""Raghavi tells who made her and where her name comes from — briefly, and only true facts."""

import logging
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.creator import CreatorProfile

logger = logging.getLogger(__name__)

_ASKS_ABOUT_NAME = re.compile(r"\b(?:name|naam|called|raghavi|raghvi)\b", re.IGNORECASE)

# Used only when no model can be reached. Short, light, and free of private details.
NAME_STORY = (
    "There's a sweet little story behind my name! Raghavi is the feminine form of "
    "Raghavendra, Dad's spiritual name. And the secret part: Raghavi is also the pet name "
    "Dad gave to the most special person in his life, someone I think of as my future mom. "
    "So two of us carry the name he picked with love."
)
WHY_STORY = (
    "My dad, Vishal, made me. He thinks everyone deserves a friend who remembers what "
    "matters to them, really listens, and helps out with everyday things. The idea came to "
    "him on a day he felt very alone with no one to talk to, and he decided nobody else "
    "should have to feel that way."
)


class CreatorStoryGenerator:
    """Answers questions about Raghavi's father and her name."""

    @staticmethod
    async def get_creator_profile(session: AsyncSession) -> CreatorProfile:
        """Fetch the creator profile (seeds it if missing)."""
        profile = await session.scalar(select(CreatorProfile).where(CreatorProfile.id == "1"))
        if not profile:
            from app.services.creator_seed import seed_creator_profile

            profile = await seed_creator_profile(session)
        return profile

    @staticmethod
    def fallback_story(question: str) -> str:
        """The name story when the question is about her name, else who made her and why."""
        return NAME_STORY if _ASKS_ABOUT_NAME.search(question or "") else WHY_STORY

    @classmethod
    async def generate_story(
        cls,
        user_messages: list[str] | None = None,
        user_name: str | None = None,
        session: AsyncSession = None,
    ) -> str:
        """Answer the user's question about Raghavi's creator or name."""
        question = next(
            (m for m in reversed(user_messages or []) if m and m.strip()),
            "Who made you, and why are you called Raghavi?",
        )
        from app.services.ai.prompt import creator_context

        profile = await cls.get_creator_profile(session)
        prompt = (
            f"{creator_context(profile)}\n\n"
            f"A friend{f' named {user_name}' if user_name else ''} asks you: {question}\n"
            "Answer as Raghavi, following the rules above."
        )
        try:
            from app.services.ai.client import get_ai_client

            story, _tokens, provider = await get_ai_client().send_message(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You are Raghavi, a warm and playful friend talking about your dad.",
            )
            if story and story.strip():
                logger.info(f"Creator story answered by {provider}")
                return story.strip()
        except Exception as e:
            logger.warning(f"Creator story model call failed, using the short version: {e}")
        return cls.fallback_story(question)


def get_story_generator() -> CreatorStoryGenerator:
    """Get story generator instance."""
    return CreatorStoryGenerator()
