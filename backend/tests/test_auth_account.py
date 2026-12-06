import os
import re
from collections.abc import AsyncGenerator

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-bytes")

from app.db.base import Base
from app.db.session import get_db_session
from app.main import app


@pytest.fixture
async def client() -> AsyncGenerator[httpx.AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_db_session() -> AsyncGenerator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client

    app.dependency_overrides.clear()
    await engine.dispose()


async def _signup(client: httpx.AsyncClient, **overrides) -> dict:
    payload = {
        "username": "vishal",
        "email": "vishal@example.com",
        "password": "super-secret-password",
        "name": "Vishal",
    }
    payload.update(overrides)
    resp = await client.post("/auth/signup", json=payload)
    assert resp.status_code == 201
    return resp.json()


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def test_update_profile(client: httpx.AsyncClient) -> None:
    tokens = await _signup(client)
    resp = await client.patch(
        "/auth/me",
        headers=_auth(tokens),
        json={"name": "Vishal Singh", "phone": "+919000000000"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Vishal Singh"
    assert body["phone"] == "+919000000000"

    me = await client.get("/auth/me", headers=_auth(tokens))
    assert me.json()["name"] == "Vishal Singh"


async def test_update_profile_duplicate_email_conflicts(client: httpx.AsyncClient) -> None:
    await _signup(client, username="taken", email="taken@example.com")
    tokens = await _signup(client)
    resp = await client.patch(
        "/auth/me", headers=_auth(tokens), json={"email": "taken@example.com"}
    )
    assert resp.status_code == 409


async def test_change_password_flow(client: httpx.AsyncClient) -> None:
    tokens = await _signup(client)

    wrong = await client.post(
        "/auth/change-password",
        headers=_auth(tokens),
        json={"current_password": "nope", "new_password": "brand-new-password"},
    )
    assert wrong.status_code == 400

    ok = await client.post(
        "/auth/change-password",
        headers=_auth(tokens),
        json={
            "current_password": "super-secret-password",
            "new_password": "brand-new-password",
        },
    )
    assert ok.status_code == 204

    old = await client.post(
        "/auth/login", json={"username": "vishal", "password": "super-secret-password"}
    )
    assert old.status_code == 401
    new = await client.post(
        "/auth/login", json={"username": "vishal", "password": "brand-new-password"}
    )
    assert new.status_code == 200


async def test_forgot_and_reset_password(client: httpx.AsyncClient, monkeypatch) -> None:
    await _signup(client)

    captured: dict[str, str] = {}

    async def fake_send_email(recipient: str, subject: str, body: str) -> bool:
        captured["recipient"] = recipient
        captured["body"] = body
        return True

    monkeypatch.setattr("app.api.auth.send_email", fake_send_email)

    forgot = await client.post("/auth/forgot-password", json={"email": "vishal@example.com"})
    assert forgot.status_code == 200
    assert captured["recipient"] == "vishal@example.com"
    code = re.search(r"code is: (\d{6})", captured["body"]).group(1)

    # Wrong code is rejected.
    bad = await client.post(
        "/auth/reset-password",
        json={"email": "vishal@example.com", "code": "000000", "new_password": "x" * 10},
    )
    assert bad.status_code == 400

    reset = await client.post(
        "/auth/reset-password",
        json={
            "email": "vishal@example.com",
            "code": code,
            "new_password": "my-reset-password",
        },
    )
    assert reset.status_code == 204

    # Old password no longer works; new one does.
    old = await client.post(
        "/auth/login", json={"username": "vishal", "password": "super-secret-password"}
    )
    assert old.status_code == 401
    new = await client.post(
        "/auth/login", json={"username": "vishal", "password": "my-reset-password"}
    )
    assert new.status_code == 200

    # Code is single-use.
    reuse = await client.post(
        "/auth/reset-password",
        json={"email": "vishal@example.com", "code": code, "new_password": "another-password"},
    )
    assert reuse.status_code == 400


async def test_forgot_password_unknown_email_is_silent(
    client: httpx.AsyncClient, monkeypatch
) -> None:
    sent = {"count": 0}

    async def fake_send_email(recipient: str, subject: str, body: str) -> bool:
        sent["count"] += 1
        return True

    monkeypatch.setattr("app.api.auth.send_email", fake_send_email)

    resp = await client.post("/auth/forgot-password", json={"email": "ghost@example.com"})
    assert resp.status_code == 200
    # No email sent for an unknown address, but the response is identical.
    assert sent["count"] == 0
