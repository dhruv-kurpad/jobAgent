from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import Job, Profile, ResumeChunk, ResumeVersion
from app.services.tailoring import select_chunks_for_tailoring

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"

NEAR = [1.0] + [0.0] * 511
FAR = [0.0] * 511 + [1.0]


def _make_job(**overrides) -> Job:
    unique = uuid4().hex
    defaults = dict(
        external_id=f"ext-{unique}",
        source="test-source",
        title="Backend Engineer",
        company="Acme Corp",
        location="Remote",
        is_remote=True,
        url=f"https://example.com/jobs/{unique}",
        description="We need a backend engineer skilled in Python and SQL.",
        fingerprint=f"fp-{unique}",
        raw={},
    )
    defaults.update(overrides)
    return Job(**defaults)


async def _ingest_baseline_resume(client, auth_headers) -> None:
    content = (FIXTURES / "resume.md").read_text()
    response = await client.post(
        "/api/v1/profiles/me/resume", data={"text": content}, headers=auth_headers
    )
    assert response.status_code == 200, response.text


# --- Unit tests for select_chunks_for_tailoring -----------------------------


async def test_select_chunks_includes_mandatory_sections_regardless_of_similarity(
    seeded, db_session
):
    profile = (await db_session.execute(select(Profile))).scalar_one()

    summary_chunk = ResumeChunk(
        profile_id=profile.id,
        section="summary",
        content="summary chunk",
        embedding=FAR,
        content_hash="summary-hash",
    )
    skills_chunk = ResumeChunk(
        profile_id=profile.id,
        section="skills",
        content="skills chunk",
        embedding=FAR,
        content_hash="skills-hash",
    )
    near_experience = ResumeChunk(
        profile_id=profile.id,
        section="experience",
        content="near experience chunk",
        embedding=NEAR,
        content_hash="near-exp-hash",
    )
    far_experience = ResumeChunk(
        profile_id=profile.id,
        section="experience",
        content="far experience chunk",
        embedding=FAR,
        content_hash="far-exp-hash",
    )
    db_session.add_all([summary_chunk, skills_chunk, near_experience, far_experience])
    await db_session.commit()

    chunks, mandatory_count = await select_chunks_for_tailoring(
        db_session, profile.id, NEAR, top_k=3
    )

    assert mandatory_count == 2
    contents = {c.content for c in chunks}
    assert "summary chunk" in contents
    assert "skills chunk" in contents
    assert "near experience chunk" in contents
    assert "far experience chunk" not in contents
    assert len(chunks) == 3


async def test_select_chunks_mandatory_exceeding_top_k_returns_all_mandatory(
    seeded, db_session
):
    profile = (await db_session.execute(select(Profile))).scalar_one()

    summary_chunk = ResumeChunk(
        profile_id=profile.id,
        section="summary",
        content="summary chunk",
        embedding=FAR,
        content_hash="summary-hash-2",
    )
    skills_chunk = ResumeChunk(
        profile_id=profile.id,
        section="skills",
        content="skills chunk",
        embedding=FAR,
        content_hash="skills-hash-2",
    )
    db_session.add_all([summary_chunk, skills_chunk])
    await db_session.commit()

    chunks, mandatory_count = await select_chunks_for_tailoring(
        db_session, profile.id, NEAR, top_k=1
    )

    assert mandatory_count == 2
    assert len(chunks) == 2
    assert {c.content for c in chunks} == {"summary chunk", "skills chunk"}


# --- Contract tests ----------------------------------------------------------


async def test_tailor_retrieval_mode_returns_201(client, seeded, auth_headers, db_session):
    await _ingest_baseline_resume(client, auth_headers)

    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    assert response.status_code == 201, response.text
    body = response.json()["resume_version"]
    assert body["status"] == "pending_approval"
    meta = body["generation_meta"]
    assert meta["mode"] == "retrieval"
    assert len(meta["retrieved_chunk_ids"]) > 0


async def test_tailor_naive_mode_returns_201(client, seeded, auth_headers, db_session):
    await _ingest_baseline_resume(client, auth_headers)

    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={"mode": "naive"}, headers=auth_headers
    )
    assert response.status_code == 201, response.text
    body = response.json()["resume_version"]
    meta = body["generation_meta"]
    assert meta["mode"] == "naive"
    assert meta["retrieved_chunk_ids"] == []


async def test_tailor_nonexistent_job_is_404(client, seeded, auth_headers):
    response = await client.post(
        f"/api/v1/jobs/{uuid4()}/tailor", json={}, headers=auth_headers
    )
    assert response.status_code == 404


async def test_tailor_with_zero_chunks_is_412(client, seeded, auth_headers, db_session):
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    assert response.status_code == 412


async def test_get_resume_version(client, seeded, auth_headers, db_session):
    await _ingest_baseline_resume(client, auth_headers)
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    tailor_response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    version_id = tailor_response.json()["resume_version"]["id"]

    response = await client.get(f"/api/v1/resume-versions/{version_id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["id"] == version_id


async def test_get_resume_version_nonexistent_is_404(client, seeded, auth_headers):
    response = await client.get(
        f"/api/v1/resume-versions/{uuid4()}", headers=auth_headers
    )
    assert response.status_code == 404


async def test_diff_default_against_baseline(client, seeded, auth_headers, db_session):
    await _ingest_baseline_resume(client, auth_headers)
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    tailor_response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    version_id = tailor_response.json()["resume_version"]["id"]

    response = await client.get(
        f"/api/v1/resume-versions/{version_id}/diff", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "unified_diff" in body
    assert "structured_diff" in body
    assert body["against_version_id"]


async def test_approve_resume_version(client, seeded, auth_headers, db_session):
    await _ingest_baseline_resume(client, auth_headers)
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    tailor_response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    version_id = tailor_response.json()["resume_version"]["id"]

    approve_response = await client.post(
        f"/api/v1/resume-versions/{version_id}/approve", headers=auth_headers
    )
    assert approve_response.status_code == 200
    assert approve_response.json()["status"] == "active"

    second_approve = await client.post(
        f"/api/v1/resume-versions/{version_id}/approve", headers=auth_headers
    )
    assert second_approve.status_code == 409


async def test_approve_demotes_previously_active_version(
    client, seeded, auth_headers, db_session
):
    await _ingest_baseline_resume(client, auth_headers)
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    first_response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    first_id = first_response.json()["resume_version"]["id"]

    second_response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    second_id = second_response.json()["resume_version"]["id"]

    approve_first = await client.post(
        f"/api/v1/resume-versions/{first_id}/approve", headers=auth_headers
    )
    assert approve_first.status_code == 200

    approve_second = await client.post(
        f"/api/v1/resume-versions/{second_id}/approve", headers=auth_headers
    )
    assert approve_second.status_code == 200

    first_version = await db_session.get(ResumeVersion, first_id)
    await db_session.refresh(first_version)
    assert first_version.status == "rejected"


async def test_reject_resume_version(client, seeded, auth_headers, db_session):
    await _ingest_baseline_resume(client, auth_headers)
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    tailor_response = await client.post(
        f"/api/v1/jobs/{job.id}/tailor", json={}, headers=auth_headers
    )
    version_id = tailor_response.json()["resume_version"]["id"]

    response = await client.post(
        f"/api/v1/resume-versions/{version_id}/reject",
        json={"reason": "not a fit"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
