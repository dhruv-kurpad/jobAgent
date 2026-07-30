"""Retrieval mechanics only — no JD-awareness or prompt assembly. The
Tailoring agent (unit 3) owns retrieval policy (top-k choice, JD-aware
querying) and calls this helper."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ResumeChunk


async def find_similar_chunks(
    session: AsyncSession, profile_id: UUID, query_embedding: list[float], top_k: int
) -> list[ResumeChunk]:
    stmt = (
        select(ResumeChunk)
        .where(ResumeChunk.profile_id == profile_id)
        .order_by(ResumeChunk.embedding.cosine_distance(query_embedding))
        .limit(top_k)
    )
    result = await session.execute(stmt)
    return list(result.scalars())
