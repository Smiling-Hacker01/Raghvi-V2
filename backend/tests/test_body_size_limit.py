"""Tests for the request-body size limit middleware."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.middleware.body_size_limit import BodySizeLimitMiddleware


def _tiny_limit_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=10)

    @app.post("/echo")
    async def echo() -> dict[str, bool]:
        return {"ok": True}

    return app


async def test_oversized_body_is_rejected_with_413():
    transport = ASGITransport(app=_tiny_limit_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/echo", content=b"x" * 50)
    assert resp.status_code == 413


async def test_small_body_passes():
    transport = ASGITransport(app=_tiny_limit_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/echo", content=b"xx")
    assert resp.status_code == 200


async def test_real_app_has_body_size_limit(client):
    from app.main import app

    assert "BodySizeLimitMiddleware" in [m.cls.__name__ for m in app.user_middleware]
    # Sanity: a normal request still works.
    assert (await client.get("/health")).status_code == 200
