from __future__ import annotations

import ssl
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import async_database_url, get_settings


def make_engine(raw_url: str, pool_size: int = 5) -> AsyncEngine:
    url, needs_ssl = async_database_url(raw_url)
    # statement_cache_size=0 keeps us safe behind a connection pooler.
    connect_args: dict = {"statement_cache_size": 0, "timeout": 10, "command_timeout": 30}
    if needs_ssl:
        # Same meaning as libpq sslmode=require: encrypted, certificate not verified,
        # because Supabase's pooler uses its own certificate authority.
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        connect_args["ssl"] = ctx
    return create_async_engine(
        url, pool_size=pool_size, max_overflow=2, pool_pre_ping=True, pool_recycle=300, connect_args=connect_args
    )


def connection_help(raw_url: str, exc: BaseException) -> str:
    """Explain a failed connection in the deploy log. Never includes the user name or password."""
    url, _ = async_database_url(raw_url)
    host = url.host or ""
    lines = [f"Cannot connect to the database at {host}:{url.port or 5432} ({type(exc).__name__})."]
    if host.startswith("db.") and host.endswith(".supabase.co"):
        lines.append("This is Supabase's direct connection, which is IPv6-only. "
                     "Set DATABASE_URL to the Session pooler URL (host ends in pooler.supabase.com, port 5432).")
    elif isinstance(exc, OSError):
        lines.append("The host could not be reached. Check the host and port in DATABASE_URL.")
    else:
        lines.append("The server refused the login. Check the user name, password and database in DATABASE_URL.")
    return "\n".join(lines)


_engine: AsyncEngine | None = None
_factory: async_sessionmaker[AsyncSession] | None = None


def engine() -> AsyncEngine:
    global _engine, _factory
    if _engine is None:
        s = get_settings()
        _engine = make_engine(s.database_url, s.database_pool_size)
        _factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session() -> AsyncSession:
    engine()
    assert _factory is not None
    return _factory()


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session() as s:
        yield s


async def dispose() -> None:
    global _engine, _factory
    if _engine is not None:
        await _engine.dispose()
    _engine = _factory = None
