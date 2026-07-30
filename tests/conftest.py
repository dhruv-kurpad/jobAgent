import os

# Unconditional override, not setdefault: tests run destructive operations
# (alembic downgrade to base) and must never touch a DATABASE_URL a dev
# shell happened to have exported for the real `db` service. TEST_DATABASE_URL
# (if set) or the docker-compose `db_test` default always wins.
# Must happen before any `app.*` module is imported: app.config.get_settings()
# and app.db's module-level engine both read DATABASE_URL at import time.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://jobagents:jobagents@localhost:5433/jobagents_test",
)
os.environ.setdefault("APP_API_KEY", "test-api-key")
os.environ.setdefault("SEED_USER_EMAIL", "dev@localhost")
os.environ.setdefault("VOYAGE_API_KEY", "test-voyage-key")

import hashlib
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import engine, get_db
from app.main import app
from app.services.embeddings import get_embedding_client


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session", autouse=True)
def _run_migrations():
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    command.upgrade(cfg, "head")
    yield
    command.downgrade(cfg, "base")


@pytest.fixture
async def db_session():
    async with engine.connect() as conn:
        await conn.begin()
        session = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()
            await conn.rollback()


@pytest.fixture
async def seeded(db_session: AsyncSession):
    from app.seed import seed_if_needed

    await seed_if_needed(db_session)
    return db_session


class FakeEmbeddingClient:
    """Deterministic fake: same text always maps to the same 512-dim vector,
    distinct texts map to (extremely likely) distinct vectors — good enough
    for dedup and ordering assertions without calling the real Voyage API."""

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [_fake_vector(t) for t in texts]


def _fake_vector(text: str) -> list[float]:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    values = [b / 255 for b in digest]
    reps = (512 // len(values)) + 1
    return (values * reps)[:512]


@pytest.fixture
async def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_embedding_client] = lambda: FakeEmbeddingClient()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ['APP_API_KEY']}"}
