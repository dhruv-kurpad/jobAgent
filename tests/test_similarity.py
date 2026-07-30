import pytest
from sqlalchemy import select

from app.models import Profile, ResumeChunk
from app.services.retrieval import find_similar_chunks

pytestmark = pytest.mark.anyio


async def test_find_similar_chunks_orders_by_cosine_distance(seeded, db_session):
    profile = (await db_session.execute(select(Profile))).scalar_one()

    near = [1.0] + [0.0] * 511
    far = [0.0] * 511 + [1.0]

    db_session.add_all(
        [
            ResumeChunk(
                profile_id=profile.id,
                section="skills",
                content="near chunk",
                embedding=near,
                content_hash="near-hash",
            ),
            ResumeChunk(
                profile_id=profile.id,
                section="skills",
                content="far chunk",
                embedding=far,
                content_hash="far-hash",
            ),
        ]
    )
    await db_session.commit()

    query = [1.0] + [0.0] * 511
    results = await find_similar_chunks(db_session, profile.id, query, top_k=2)

    assert [r.content for r in results] == ["near chunk", "far chunk"]
