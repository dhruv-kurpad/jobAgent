import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from app.db import engine

pytestmark = pytest.mark.anyio


async def test_tables_match_spec():
    async with engine.connect() as conn:
        table_names = await conn.run_sync(lambda c: inspect(c).get_table_names())
    assert {"users", "profiles", "resume_chunks", "resume_versions", "events"} <= set(table_names)


async def test_resume_chunks_columns_and_indexes():
    async with engine.connect() as conn:
        columns = await conn.run_sync(lambda c: inspect(c).get_columns("resume_chunks"))
        indexes = await conn.run_sync(lambda c: inspect(c).get_indexes("resume_chunks"))

    column_names = {c["name"] for c in columns}
    assert column_names == {
        "id",
        "profile_id",
        "section",
        "content",
        "embedding",
        "metadata",
        "content_hash",
        "updated_at",
    }

    index_names = {i["name"] for i in indexes}
    assert "ix_resume_chunks_profile_id_content_hash" in index_names
    assert "ix_resume_chunks_profile_id_section" in index_names
    assert "ix_resume_chunks_embedding_hnsw" in index_names


async def test_events_indexes():
    async with engine.connect() as conn:
        indexes = await conn.run_sync(lambda c: inspect(c).get_indexes("events"))
    index_names = {i["name"] for i in indexes}
    assert {"ix_events_kind_created_at", "ix_events_entity_type_entity_id", "ix_events_created_at"} <= index_names


async def test_pgvector_extension_and_embedding_column_type():
    async with engine.connect() as conn:
        ext_result = await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
        assert ext_result.first() is not None

        type_result = await conn.execute(
            text(
                "SELECT udt_name FROM information_schema.columns "
                "WHERE table_name = 'resume_chunks' AND column_name = 'embedding'"
            )
        )
        assert type_result.scalar_one() == "vector"


async def _table_names() -> set[str]:
    async with engine.connect() as conn:
        return set(await conn.run_sync(lambda c: inspect(c).get_table_names()))


def test_downgrade_then_upgrade_round_trips():
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    command.downgrade(cfg, "base")
    try:
        table_names = asyncio.run(_table_names())
        assert "resume_chunks" not in table_names
        assert "users" not in table_names
    finally:
        command.upgrade(cfg, "head")
