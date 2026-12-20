"""Raghavi's creator story: true facts only, told briefly, with the family kept private."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.creator import CreatorProfile
from app.services.ai.prompt import (
    _get_static_creator_context,
    creator_context,
    get_creator_context,
)
from app.services.creator_seed import CREATOR_DATA, seed_creator_profile
from app.services.creator_story import NAME_STORY, WHY_STORY, CreatorStoryGenerator

# Never stored, never sent to a model, never shown to anyone.
PRIVATE = ["Disha", "Saini", "Shyam", "Urmila", "instagram", "eccedentesiast"]


def _no_private_details(text: str) -> None:
    for word in PRIVATE:
        assert word.lower() not in text.lower(), word


@pytest.mark.asyncio
async def test_seed_creator_profile(test_db):
    async with test_db() as session:
        profile = await seed_creator_profile(session)
        assert profile.id == "1"
        assert profile.name == "Vishal Singh Kushwaha"
        assert profile.github_url == "https://github.com/Smiling-Hacker01"


def test_family_names_and_instagram_are_not_stored():
    columns = set(CreatorProfile.__table__.columns.keys())
    assert not {"father_name", "mother_name", "girlfriend_name", "instagram_url"} & columns
    _no_private_details(repr(CREATOR_DATA))


@pytest.mark.asyncio
async def test_context_has_the_story_and_keeps_secrets(test_db):
    async with test_db() as session:
        await seed_creator_profile(session)
        context = await get_creator_context(session)
    for text in (context, _get_static_creator_context()):
        _no_private_details(text)
        assert "Raghavendra" in text and "pet name" in text and "future mom" in text
        assert "secret" in text and "Dad ne kisi ko bhi batane se mana kiya hai" in text
        assert "parents'" in text  # parents' names are private
        assert "remembers" in text and "listens" in text  # why he made her
        assert "Answer only what was asked" in text
        assert "never invent" in text


def test_hobbies_are_listed_as_written():
    profile = CreatorProfile(**CREATOR_DATA)
    text = creator_context(profile)
    assert "weight lifting, reading, exploring, astronomy, space, nature" in text
    assert "W, e, i" not in text


def test_loneliness_is_one_light_line():
    text = _get_static_creator_context()
    assert text.count("alone") == 1
    assert "no one ever has to feel alone" not in text


def test_short_stories_when_no_model_answers():
    assert CreatorStoryGenerator.fallback_story("tumhara naam Raghavi kyun hai?") == NAME_STORY
    assert CreatorStoryGenerator.fallback_story("who made you?") == WHY_STORY
    for story in (NAME_STORY, WHY_STORY):
        _no_private_details(story)
        assert len(story.split()) < 70


@pytest.mark.asyncio
async def test_story_comes_from_the_model_with_the_context(test_db):
    async with test_db() as session:
        await seed_creator_profile(session)
        ai = MagicMock()
        ai.send_message = AsyncMock(return_value=("Mere naam ki ek pyaari si kahani hai…", 10, "m"))
        with patch("app.services.ai.client.get_ai_client", return_value=ai):
            story = await CreatorStoryGenerator.generate_story(
                user_messages=["tumhara naam kisne rakha?"], session=session
            )
        assert story == "Mere naam ki ek pyaari si kahani hai…"
        prompt = ai.send_message.call_args.kwargs["messages"][0]["content"]
        assert "tumhara naam kisne rakha?" in prompt and "Raghavendra" in prompt
        _no_private_details(prompt)

        ai.send_message = AsyncMock(side_effect=RuntimeError("down"))
        with patch("app.services.ai.client.get_ai_client", return_value=ai):
            story = await CreatorStoryGenerator.generate_story(
                user_messages=["what does your name mean?"], session=session
            )
        assert story == NAME_STORY


@pytest.mark.asyncio
async def test_profile_endpoint_shares_nothing_private(client, test_session):
    await seed_creator_profile(test_session)
    res = await client.get("/creator/profile")
    assert res.status_code == 200
    body = res.json()
    assert not {"father_name", "mother_name", "girlfriend_name", "instagram_url"} & set(body)
    _no_private_details(res.text)
