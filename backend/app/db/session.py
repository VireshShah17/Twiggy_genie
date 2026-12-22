import os
from collections.abc import AsyncGenerator
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool
from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _prepare_async_url(raw_url: str) -> tuple[str, dict]:
    """
        Normalize Neon/Supabase Postgres URLs for asyncpg and handle SSL cleanly.
    """
    connect_args: dict = {}
    url = raw_url.strip()

    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    if url.startswith("postgresql+asyncpg://"):
        parsed = urlparse(url)
        query_params = dict(parse_qsl(parsed.query))
        ssl_mode = query_params.pop("sslmode", None)
        query_params.pop("channel_binding", None)  # unsupported by asyncpg

        if ssl_mode and ssl_mode != "disable":
            connect_args["ssl"] = "require"
        
        url = urlunparse(parsed._replace(query = urlencode(query_params)))

    return url, connect_args


settings = get_settings()
_db_url, _connect_args = _prepare_async_url(settings.database_url)
_is_serverless = bool(os.getenv("VERCEL"))
_is_sqlite = _db_url.startswith("sqlite")

if _is_sqlite:
    _connect_args["timeout"] = 15

engine_kwargs: dict = {"echo": False, "connect_args": _connect_args}

if _is_serverless and not _is_sqlite:
    engine_kwargs["poolclass"] = NullPool

engine = create_async_engine(_db_url, **engine_kwargs)
AsyncSessionLocal = async_sessionmaker(engine, class_ = AsyncSession, expire_on_commit = False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
