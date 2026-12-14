"""Tests for subscription-tier voice gating (ElevenLabs for paid, edge_tts for free)."""

import pytest

import app.services.voice.voice_adapter_builder as vb
from app.services.subscription_service import SubscriptionService


class _Sub:
    def __init__(self, plan_id):
        self.plan_id = plan_id


@pytest.mark.asyncio
async def test_is_premium_user_true_only_for_paid_plan(monkeypatch):
    async def _none(user_id, session):
        return None

    async def _free(user_id, session):
        return _Sub("free")

    async def _paid(user_id, session):
        return _Sub("premium")

    monkeypatch.setattr(SubscriptionService, "get_user_subscription", _none)
    assert await SubscriptionService.is_premium_user("u", None) is False

    monkeypatch.setattr(SubscriptionService, "get_user_subscription", _free)
    assert await SubscriptionService.is_premium_user("u", None) is False

    monkeypatch.setattr(SubscriptionService, "get_user_subscription", _paid)
    assert await SubscriptionService.is_premium_user("u", None) is True


class _SettingsNoKey:
    elevenlabs_api_key = ""
    elevenlabs_voice_id = ""


class _SettingsWithVoice:
    elevenlabs_api_key = "k"
    elevenlabs_voice_id = "raghvi_voice_123"


def test_voice_id_free_user_always_edge(monkeypatch):
    monkeypatch.setattr(vb, "get_settings", lambda: _SettingsWithVoice())
    # Free users never get the premium cloned voice, even when one is configured.
    assert vb.voice_id_for_tier(False) == "hi-IN-SwaraNeural"


def test_voice_id_premium_uses_cloned_voice_when_configured(monkeypatch):
    monkeypatch.setattr(vb, "get_settings", lambda: _SettingsWithVoice())
    assert vb.voice_id_for_tier(True) == "raghvi_voice_123"


def test_voice_id_premium_falls_back_without_key(monkeypatch):
    monkeypatch.setattr(vb, "get_settings", lambda: _SettingsNoKey())
    assert vb.voice_id_for_tier(True) == "hi-IN-SwaraNeural"


def test_tiered_adapter_builds_for_both_tiers():
    # Smoke: both tiers build a usable adapter without raising (no API keys in test env).
    assert vb.build_tiered_voice_adapter(True) is not None
    assert vb.build_tiered_voice_adapter(False) is not None
