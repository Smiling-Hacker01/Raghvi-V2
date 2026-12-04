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


def test_neon_sslmode_is_translated_to_asyncpg_ssl():
    # asyncpg rejects libpq's `sslmode`; it must become `ssl`.
    assert (
        _url("postgresql://u:p@ep-x-pooler.aws.neon.tech/raghvi?sslmode=require")
        == "postgresql+asyncpg://u:p@ep-x-pooler.aws.neon.tech/raghvi?ssl=require"
    )


def test_sslmode_translation_preserves_other_query_params():
    assert (
        _url("postgres://u:p@h/db?sslmode=verify-full&application_name=raghvi")
        == "postgresql+asyncpg://u:p@h/db?ssl=verify-full&application_name=raghvi"
    )


def test_url_without_sslmode_keeps_query_untouched():
    assert _url("postgresql://u:p@h/db?connect_timeout=5") == (
        "postgresql+asyncpg://u:p@h/db?connect_timeout=5"
    )


def test_channel_binding_is_dropped():
    # asyncpg does not accept libpq's `channel_binding`; it must be removed.
    assert _url("postgresql://u:p@h/db?channel_binding=require") == (
        "postgresql+asyncpg://u:p@h/db"
    )


def test_full_neon_pooled_string_is_normalized():
    # The exact shape Neon hands out: sslmode -> ssl, channel_binding dropped.
    raw = (
        "postgresql://neondb_owner:pw@ep-x-pooler.c-8.us-east-2.aws.neon.tech"
        "/neondb?sslmode=require&channel_binding=require"
    )
    assert _url(raw) == (
        "postgresql+asyncpg://neondb_owner:pw@ep-x-pooler.c-8.us-east-2.aws.neon.tech"
        "/neondb?ssl=require"
    )


def test_other_libpq_only_params_are_dropped():
    assert _url("postgres://u:p@h/db?gssencmode=disable&sslrootcert=/x&options=-c") == (
        "postgresql+asyncpg://u:p@h/db"
    )
