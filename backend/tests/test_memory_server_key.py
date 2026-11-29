"""Server-derived per-user encryption for critical memories (P1-3)."""

import pytest
from cryptography.exceptions import InvalidTag

from app.models.memory import Memory
from app.services.memory.encryption import EncryptionService
from app.services.memory.service import MemoryService


def test_server_key_roundtrip():
    enc = EncryptionService.encrypt_for_user("my secret note", "user-xyz")
    assert enc != "my secret note"
    assert EncryptionService.decrypt_for_user(enc, "user-xyz") == "my secret note"


def test_server_key_wrong_user_cannot_decrypt():
    enc = EncryptionService.encrypt_for_user("my secret note", "user-a")
    with pytest.raises(InvalidTag):
        EncryptionService.decrypt_for_user(enc, "user-b")


def test_readable_content_passes_plaintext_through():
    memory = Memory(user_id="u", content="hello world", is_encrypted=False)
    assert MemoryService.readable_content(memory) == "hello world"


async def test_critical_memory_is_encrypted_and_readable(test_session, user):
    content = "my banking password: SuperSecret123 card 4111111111111111"
    memory, _approved, detection = await MemoryService.create_memory(
        user_id=str(user.id), content=content, session=test_session
    )
    await test_session.commit()

    assert detection["severity_level"] == "critical"
    assert memory.is_encrypted is True
    assert memory.content != content  # stored as ciphertext
    assert MemoryService.readable_content(memory) == content  # decryptable with JWT alone
