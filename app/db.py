from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings


def make_engine(database_url: str) -> AsyncEngine:
    # NullPool: asyncpg connections are bound to the event loop they were
    # opened in. A persistent pool would hand out connections across
    # different loops (e.g. one per pytest-anyio test function) and break
    # with "another operation is in progress" errors. No pooling overhead
    # concern here — this is a single-user app.
    return create_async_engine(database_url, poolclass=NullPool)


engine = make_engine(get_settings().database_url)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as session:
        yield session


async def ping_db(target_engine: AsyncEngine | None = None) -> bool:
    target_engine = target_engine or engine
    try:
        async with target_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
