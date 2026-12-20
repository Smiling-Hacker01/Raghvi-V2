"""Raghvi answers mail questions from the real inbox, never from a guess.

Covers recognising the question (Hinglish, Devanagari), syncing before answering, the
details the reply gets, follow-ups, and the status the live stream shows while looking.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

import app.services.email_lookup as email_lookup
from app.models.communication import CommunicationItem
from app.models.connected_account import ConnectedAccount
from app.models.conversation import Conversation
from app.models.message import Message
from app.services.command_text import command_text_for
from app.services.communication_service import CommunicationService
from app.services.connected_account_service import ConnectedAccountService
from app.services.email_lookup import (
    check_email_context,
    email_question_before,
    emails_context,
    parse_email_intent,
    refresh_inbox,
)

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)


# ── Recognising the question ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "Hey koi nayi mail hai kya . ?",
        "inbox mein kya hai",
        "meri mails dikhao",
        "Any emails today?",
        "aaj koi important mail aayi?",
        "कोई नई मेल है क्या",
        "gmail check karo",
    ],
)
def test_mail_questions_reach_the_inbox(text):
    intent = CommunicationService.parse_communication_intent(text)
    assert intent is not None and intent["type"] == "check_email"


@pytest.mark.parametrize(
    "text",
    [
        "rahul ko mail bhejo ki main late hoon",
        "mera email id kya hai",
        "send an email to priya",
        "gmail connect kaise karu",
        "aaj mausam kaisa hai",
    ],
)
def test_other_mail_talk_is_not_an_inbox_check(text):
    assert parse_email_intent(text) is None


@pytest.mark.parametrize(
    ("text", "sender"),
    [
        ("Rahul ka mail aaya kya", "Rahul"),
        ("any mail from Amazon?", "Amazon"),
        ("koi nayi mail hai kya", None),
        ("kya meri koi mail aayi", None),
    ],
)
def test_sender_is_only_taken_when_named(text, sender):
    assert parse_email_intent(text)["sender"] == sender


def test_unread_only_when_asked_and_reply_still_detected():
    assert parse_email_intent("unread mails dikhao")["unread_only"] is True
    assert parse_email_intent("koi nayi mail hai")["unread_only"] is False
    reply = parse_email_intent("office wali mail ka reply kar do")
    assert reply["type"] == "reply_email" and reply["account_label"] == "work"


# ── What the reply is told ───────────────────────────────────────────────────


def _mail(**kw):
    base = dict(
        sender="hr@acme.in",
        sender_name="Acme HR",
        recipient="me@gmail.com",
        subject="Interview on Monday",
        body="Hi, please confirm   your slot\nfor Monday 11 am.",
        account_label="Personal Gmail",
        is_read=False,
        received_at=datetime(2026, 12, 20, 8, 30),
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_context_carries_every_real_detail_and_the_honesty_rules():
    ctx = emails_context([_mail()], fresh=True, timezone="Asia/Kolkata", now=NOW)
    assert "Acme HR <hr@acme.in>" in ctx
    assert "Personal Gmail (me@gmail.com)" in ctx
    assert "today 2:00 PM" in ctx  # 08:30 UTC in India
    assert "unread" in ctx
    assert "Subject: Interview on Monday" in ctx
    assert "please confirm your slot for Monday" in ctx
    assert "never add, rename or invent" in ctx
    assert "never insist" in ctx
    assert "never call a read email new" in ctx
    assert "may be missing" not in ctx


def test_context_says_when_nothing_is_there_and_when_sync_failed():
    ctx = emails_context([], fresh=False, timezone="UTC", sender="Rahul", now=NOW)
    assert "[EMAIL: NOTHING FOUND (from Rahul)]" in ctx
    assert "may be missing" in ctx
    assert "Do not make one up" in ctx


def test_older_mail_shows_its_date():
    ctx = emails_context(
        [_mail(received_at=datetime(2026, 12, 1, 9, 5), is_read=True)],
        fresh=True,
        timezone="UTC",
        now=NOW,
    )
    assert "01 Dec 2026 9:05 AM" in ctx and "read" in ctx


# ── Syncing before answering ─────────────────────────────────────────────────


def _account(user_id: str, synced_ago: timedelta | None) -> ConnectedAccount:
    synced = None if synced_ago is None else datetime.now(UTC).replace(tzinfo=None) - synced_ago
    return ConnectedAccount(
        user_id=user_id,
        account_type="email",
        provider="gmail",
        account_label="Personal Gmail",
        identifier="me@gmail.com",
        is_active=True,
        last_synced_at=synced,
    )


class _NoSession:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def separate_session(monkeypatch):
    monkeypatch.setattr("app.db.session.async_session_maker", lambda: _NoSession())


async def test_freshly_synced_inbox_is_not_synced_again(test_session, user, separate_session):
    test_session.add(_account(str(user.id), timedelta(seconds=30)))
    await test_session.commit()
    sync = AsyncMock()
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=sync):
        assert await refresh_inbox(str(user.id), test_session) is True
    sync.assert_not_awaited()


async def test_no_active_account_means_nothing_to_sync(test_session, user, separate_session):
    sync = AsyncMock()
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=sync):
        assert await refresh_inbox(str(user.id), test_session) is True
    sync.assert_not_awaited()


async def test_stale_inbox_is_synced_first(test_session, user, separate_session):
    test_session.add(_account(str(user.id), timedelta(minutes=30)))
    await test_session.commit()
    sync = AsyncMock(return_value=[SimpleNamespace(status="success", account_label="Gmail")])
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=sync):
        assert await refresh_inbox(str(user.id), test_session) is True
    sync.assert_awaited_once()


async def test_failed_sync_is_reported_not_hidden(test_session, user, separate_session):
    test_session.add(_account(str(user.id), None))
    await test_session.commit()
    sync = AsyncMock(return_value=[SimpleNamespace(status="error", account_label="Gmail")])
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=sync):
        assert await refresh_inbox(str(user.id), test_session) is False

    boom = AsyncMock(side_effect=RuntimeError("network down"))
    with patch.object(ConnectedAccountService, "sync_all_accounts", new=boom):
        assert await refresh_inbox(str(user.id), test_session) is False


async def test_slow_sync_does_not_keep_the_user_waiting(
    test_session, user, separate_session, monkeypatch
):
    test_session.add(_account(str(user.id), None))
    await test_session.commit()
    monkeypatch.setattr(email_lookup, "SYNC_TIMEOUT_SECONDS", 0.05)

    async def slow(**kwargs):
        await asyncio.sleep(5)

    with patch.object(ConnectedAccountService, "sync_all_accounts", new=slow):
        assert await refresh_inbox(str(user.id), test_session) is False


async def test_check_lists_only_mail_really_in_the_inbox(test_session, user, separate_session):
    test_session.add(_account(str(user.id), timedelta(seconds=10)))
    test_session.add(
        CommunicationItem(
            user_id=str(user.id),
            channel="email",
            sender="alerts@bank.in",
            sender_name="Bank Alerts",
            recipient="me@gmail.com",
            subject="Statement ready",
            body="Your December statement is ready.",
            account_label="Personal Gmail",
            is_read=False,
        )
    )
    await test_session.commit()
    intent = parse_email_intent("koi nayi mail hai kya")
    ctx = await check_email_context(intent, str(user.id), test_session, "Asia/Kolkata")
    assert "Bank Alerts <alerts@bank.in>" in ctx
    assert "Statement ready" in ctx
    assert "[EMAIL: 1 LATEST" in ctx


async def test_nothing_from_a_named_sender_still_shows_the_real_inbox(
    test_session, user, separate_session
):
    test_session.add(_account(str(user.id), timedelta(seconds=10)))
    test_session.add(
        CommunicationItem(
            user_id=str(user.id),
            channel="email",
            sender="alerts@bank.in",
            sender_name="Bank Alerts",
            recipient="me@gmail.com",
            subject="Statement ready",
            body="Due Rs 4,560 by 5 Jan.",
            account_label="Personal Gmail",
            is_read=False,
        )
    )
    await test_session.commit()
    intent = parse_email_intent("mujhe DesignStudio ki koi mail nahi dikh rahi")
    assert intent["sender"] == "DesignStudio"
    ctx = await check_email_context(intent, str(user.id), test_session, "UTC")
    assert "[EMAIL: NOTHING FOUND (from DesignStudio)]" in ctx
    assert "newest emails in the inbox" in ctx
    assert "Bank Alerts <alerts@bank.in>" in ctx


# ── Follow-ups ───────────────────────────────────────────────────────────────


def test_follow_up_finds_the_mail_question_it_belongs_to():
    earlier = ["kis company se aayi?", "koi nayi mail hai kya"]
    assert email_question_before(earlier) == "koi nayi mail hai kya"


def test_follow_up_stops_at_another_topic():
    assert email_question_before(["kal subah 6 baje alarm laga do", "koi mail hai?"]) is None
    assert email_question_before(["aaj kya khana banaun"]) is None


async def _say(session, user, content: str, age: timedelta) -> None:
    conversation = Conversation(user_id=str(user.id), title="Conversation")
    session.add(conversation)
    await session.flush()
    session.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content=content,
            created_at=datetime.now(UTC).replace(tzinfo=None) - age,
        )
    )
    await session.commit()


async def test_follow_up_looks_at_the_inbox_again(test_session, user):
    await _say(test_session, user, "Hey koi nayi mail hai kya", timedelta(minutes=2))
    text = await command_text_for("kis company se aayi hai?", str(user.id), test_session)
    assert text == "Hey koi nayi mail hai kya"


async def test_old_mail_question_is_not_picked_up(test_session, user):
    await _say(test_session, user, "Hey koi nayi mail hai kya", timedelta(hours=2))
    text = await command_text_for("kis company se aayi hai?", str(user.id), test_session)
    assert text == "kis company se aayi hai?"


# ── The live stream shows that Raghvi is looking ─────────────────────────────


def _events(body: str) -> list[str]:
    return [
        line[len("event:") :].strip() for line in body.splitlines() if line.startswith("event:")
    ]


@pytest.fixture
def _stub_live(monkeypatch):
    import app.services.ai.providers.gemini as gemini_module
    import app.services.voice.voice_adapter_builder as voice_builder
    from app.services.subscription_service import SubscriptionService

    seen = {}

    class _Gemini:
        def __init__(self, *a, **k):
            pass

        async def send_message_stream(self, messages, system_prompt, **kwargs):
            seen["prompt"] = system_prompt
            yield "<voice_text>ठीक है</voice_text><chat_text>Okay</chat_text>"

    class _Voice:
        async def synthesize_speech(self, request):
            return SimpleNamespace(audio_data=b"A", audio_format="wav")

    async def _premium(*a, **k):
        return False

    monkeypatch.setattr(gemini_module, "GeminiAdapter", _Gemini)
    monkeypatch.setattr(voice_builder, "build_tiered_voice_adapter", lambda p: _Voice())
    monkeypatch.setattr(SubscriptionService, "has_premium_access", _premium)
    return seen


async def test_stream_shows_it_is_checking_mail(
    client: AsyncClient, auth_headers: dict, _stub_live
):
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "koi nayi mail hai kya"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert _events(resp.text)[:2] == ["meta", "status"]
    assert '"text": "Checking your mail"' in resp.text
    assert _events(resp.text)[-1] == "done"
    # No account connected: she says so instead of listing mail.
    assert "[EMAIL: NOT CONNECTED]" in _stub_live["prompt"]


async def test_plain_chat_has_no_status(client: AsyncClient, auth_headers: dict, _stub_live):
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "kaisi ho?"},
        headers=auth_headers,
    )
    assert "status" not in _events(resp.text)


async def test_lookup_failure_ends_the_stream_honestly(
    client: AsyncClient, auth_headers: dict, _stub_live, monkeypatch
):
    import app.api.chat as chat_api

    async def broken(*a, **k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(chat_api, "_build_live_system_prompt", broken)
    resp = await client.post(
        "/chat/live-gemini-voice/stream",
        json={"message": "koi nayi mail hai kya"},
        headers=auth_headers,
    )
    assert _events(resp.text) == ["meta", "status", "error"]
    assert '"retryable": false' in resp.text
