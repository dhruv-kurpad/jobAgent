from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models import ResumeChunk, ResumeVersion

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("filename", ["resume.md", "resume.txt", "resume.docx", "resume.pdf"])
async def test_ingest_file_formats_produce_baseline_version_and_chunks(
    client, seeded, auth_headers, db_session, filename
):
    content = (FIXTURES / filename).read_bytes()
    response = await client.post(
        "/api/v1/profiles/me/resume",
        files={"file": (filename, content)},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["chunk_count"] > 0
    assert body["document"]["full_name"] == "Jamie Rivera"

    version = (
        await db_session.execute(
            select(ResumeVersion).where(ResumeVersion.id == body["baseline_resume_version_id"])
        )
    ).scalar_one()
    assert version.status == "active"
    assert version.job_id is None
    assert version.generation_meta["source"] == "ingest"

    chunks = (
        await db_session.execute(
            select(ResumeChunk).where(ResumeChunk.profile_id == version.profile_id)
        )
    ).scalars().all()
    assert len(chunks) == body["chunk_count"]
    assert all(len(c.embedding) == 512 for c in chunks)


async def test_ingest_raw_text(client, seeded, auth_headers):
    text = (FIXTURES / "resume.txt").read_text()
    response = await client.post(
        "/api/v1/profiles/me/resume", data={"text": text}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["chunk_count"] > 0


async def test_ingest_requires_exactly_one_of_file_or_text(client, seeded, auth_headers):
    neither = await client.post("/api/v1/profiles/me/resume", headers=auth_headers)
    assert neither.status_code == 400

    both = await client.post(
        "/api/v1/profiles/me/resume",
        data={"text": "hello"},
        files={"file": ("resume.txt", b"hello")},
        headers=auth_headers,
    )
    assert both.status_code == 400


async def test_ingest_unsupported_extension_is_422(client, seeded, auth_headers):
    response = await client.post(
        "/api/v1/profiles/me/resume",
        files={"file": ("resume.exe", b"not a resume")},
        headers=auth_headers,
    )
    assert response.status_code == 422


async def test_reingest_dedups_unchanged_content_and_updates_changed_chunk(
    client, seeded, auth_headers, db_session
):
    original = (FIXTURES / "resume.md").read_text()

    first = await client.post(
        "/api/v1/profiles/me/resume", data={"text": original}, headers=auth_headers
    )
    chunk_count = first.json()["chunk_count"]

    second = await client.post(
        "/api/v1/profiles/me/resume", data={"text": original}, headers=auth_headers
    )
    assert second.json()["chunk_count"] == chunk_count

    total = (
        await db_session.execute(select(func.count()).select_from(ResumeChunk))
    ).scalar_one()
    assert total == chunk_count

    modified = original.replace(
        "Reduced p95 API latency by 40% through query optimization",
        "Reduced p95 API latency by 55% through query optimization",
    )
    third = await client.post(
        "/api/v1/profiles/me/resume", data={"text": modified}, headers=auth_headers
    )
    assert third.status_code == 200
    assert third.json()["chunk_count"] == chunk_count

    total_after = (
        await db_session.execute(select(func.count()).select_from(ResumeChunk))
    ).scalar_one()
    assert total_after == chunk_count
