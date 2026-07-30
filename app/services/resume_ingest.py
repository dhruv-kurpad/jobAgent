from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import ResumeChunk, ResumeVersion
from app.schemas.resume_document import ResumeDocument
from app.services.chunking import chunk_document
from app.services.embeddings import EmbeddingClient
from app.services.events import emit_event


@dataclass(frozen=True)
class IngestResult:
    version: ResumeVersion
    chunk_count: int


async def ingest_resume(
    session: AsyncSession,
    profile_id: UUID,
    doc: ResumeDocument,
    embedding_client: EmbeddingClient,
) -> IngestResult:
    drafts = chunk_document(doc)
    # Network call happens before any DB statement runs, so a failure here
    # leaves nothing written (session hasn't opened a transaction yet).
    embeddings = await embedding_client.embed([d.content for d in drafts])

    version = await _upsert_baseline_version(session, profile_id, doc)

    new_hashes = {d.content_hash for d in drafts}
    stale_filter = [ResumeChunk.profile_id == profile_id]
    if new_hashes:
        stale_filter.append(ResumeChunk.content_hash.notin_(new_hashes))
    await session.execute(delete(ResumeChunk).where(*stale_filter))

    if drafts:
        embedding_model = get_settings().embedding_model
        now = datetime.now(UTC)
        values = [
            {
                "profile_id": profile_id,
                "section": draft.section,
                "content": draft.content,
                "embedding": embedding,
                "metadata": {"embedding_model": embedding_model},
                "content_hash": draft.content_hash,
                "updated_at": now,
            }
            for draft, embedding in zip(drafts, embeddings, strict=True)
        ]
        # Use the Core Table, not the ORM class: pg_insert(ResumeChunk) resolves
        # dict/set_ keys against ORM attribute names, where "metadata" collides
        # with the reserved DeclarativeBase.metadata descriptor instead of the
        # mapped `chunk_metadata` column. The Core table uses raw column names.
        chunks_table = ResumeChunk.__table__
        stmt = pg_insert(chunks_table).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[chunks_table.c.profile_id, chunks_table.c.content_hash],
            set_={
                "section": stmt.excluded.section,
                "content": stmt.excluded.content,
                "embedding": stmt.excluded.embedding,
                "metadata": stmt.excluded.metadata,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await session.execute(stmt)

    await emit_event(
        session,
        "resume.ingested",
        "resume_version",
        version.id,
        payload={"chunk_count": len(drafts)},
    )
    await session.commit()

    return IngestResult(version=version, chunk_count=len(drafts))


async def _upsert_baseline_version(
    session: AsyncSession, profile_id: UUID, doc: ResumeDocument
) -> ResumeVersion:
    result = await session.execute(
        select(ResumeVersion).where(
            ResumeVersion.profile_id == profile_id, ResumeVersion.job_id.is_(None)
        )
    )
    version = result.scalar_one_or_none()
    now = datetime.now(UTC)
    content = doc.model_dump()

    if version is None:
        version = ResumeVersion(
            profile_id=profile_id,
            job_id=None,
            content=content,
            status="active",
            generation_meta={"source": "ingest"},
            created_at=now,
            updated_at=now,
        )
        session.add(version)
    else:
        version.content = content
        version.status = "active"
        version.generation_meta = {"source": "ingest"}
        version.updated_at = now

    await session.flush()
    return version
