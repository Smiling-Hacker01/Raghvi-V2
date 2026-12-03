"""The DB URL is coerced to the asyncpg driver (for Render and similar hosts)."""

from app.core.config import Settings


def _url(raw: str) -> str:
    return Settings(database_url=raw, jwt_secret_key="x").database_url


def test_bare_postgresql_url_gets_asyncpg_driver():
    assert _url("postgresql://u:p@h:5432/db") == "postgresql+asyncpg://u:p@h:5432/db"


def test_legacy_postgres_scheme_gets_asyncpg_driver():
    assert _url("postgres://u:p@h/db") == "postgresql+asyncpg://u:p@h/db"


def test_async_url_is_unchanged():
    assert _url("postgresql+asyncpg://u:p@h/db") == "postgresql+asyncpg://u:p@h/db"


def test_sqlite_url_is_unchanged():
    assert _url("sqlite+aiosqlite:///:memory:") == "sqlite+aiosqlite:///:memory:"
