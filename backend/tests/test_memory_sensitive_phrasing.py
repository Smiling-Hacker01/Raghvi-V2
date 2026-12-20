"""Secrets said the way people actually say them are held back and encrypted, never stored as
plaintext, and ordinary sentences that only mention these words stay public."""

from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.memory import Memory
from app.services.memory.encryption import EncryptionService
from app.services.memory.rules.engine import SensitivityEngine
from app.services.memory.service import MemoryEncryptionError, MemoryService


@pytest.mark.parametrize(
    "content",
    [
        "my password is hunter2",
        "My Gmail password was Summer@2024",
        "wifi password hai rahul@123",
        "mera password rahul@123 hai",
        "my UPI PIN is 4321",
        "ATM pin 5678",
        "the OTP was 829301",
        "OTP hai 482910",
        "card cvv is 123",
        "my API key is sk-live-abc123",
        "access token: eyJhbGciOi",
        "my aadhaar number is 2345 6789 0123",
        "PAN is ABCDE1234F",
    ],
)
def test_secrets_in_natural_phrasing_are_critical(content):
    assert SensitivityEngine().analyze(content).severity_level == "critical", content


@pytest.mark.parametrize(
    "content",
    [
        "I forgot my password yesterday",
        "remind me to change my password",
        "password reset karna hai",
        "my pin code is 110001",
        "I need an OTP for the bank login",
        "I live in a 2 BHK flat",
        "I was born in 1994",
        "my favourite number is 7",
    ],
)
def test_ordinary_mentions_stay_public(content):
    assert SensitivityEngine().analyze(content).severity_level == "public", content


@pytest.mark.parametrize("content", ["call me on 98765 43210", "my number is +91-9876543210"])
def test_indian_mobile_numbers_need_approval(content):
    assert SensitivityEngine().analyze(content).severity_level == "sensitive", content


@pytest.mark.asyncio
async def test_spoken_password_is_encrypted_and_held(test_db, user):
    async with test_db() as session:
        memory, approved, detection = await MemoryService.create_memory(
            user_id=str(user.id), content="my password is hunter2", session=session
        )
        assert approved is False and detection["severity_level"] == "critical"
        assert memory.is_encrypted and "hunter2" not in memory.content
        assert MemoryService.readable_content(memory) == "my password is hunter2"


@pytest.mark.asyncio
async def test_unencryptable_secret_is_not_saved(test_db, user):
    async with test_db() as session:
        with (
            patch.object(EncryptionService, "encrypt_for_user", side_effect=RuntimeError("no key")),
            pytest.raises(MemoryEncryptionError),
        ):
            await MemoryService.create_memory(
                user_id=str(user.id), content="my password is hunter2", session=session
            )
        rows = (await session.execute(select(Memory))).scalars().all()
        assert all("hunter2" not in m.content for m in rows)
