"""Tests for security hardening: headers, CORS allowlist, rate limiting."""

from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address


async def test_security_headers_present(client):
    resp = await client.get("/health")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
    assert "strict-transport-security" in resp.headers


async def test_cors_has_no_wildcard_for_unlisted_origin(client):
    resp = await client.get("/health", headers={"Origin": "http://evil.example"})
    header_names = {k.lower() for k in resp.headers}
    assert "access-control-allow-origin" not in header_names


async def test_app_has_rate_limiter_configured():
    from app.main import app

    assert app.state.limiter is not None
    assert "SlowAPIMiddleware" in [m.cls.__name__ for m in app.user_middleware]


async def test_rate_limiter_blocks_after_limit():
    app = FastAPI()
    app.state.limiter = Limiter(key_func=get_remote_address, default_limits=["2/minute"])
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)

    @app.get("/ping")
    async def ping(request: Request):
        return {"ok": True}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        statuses = [(await c.get("/ping")).status_code for _ in range(3)]

    assert statuses == [200, 200, 429]
