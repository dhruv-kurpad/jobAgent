from pathlib import Path
from uuid import uuid4

import pytest

from app.models import Job

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"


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


async def _create_job_with_active_resume(client, auth_headers, db_session) -> str:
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
    assert approve_response.status_code == 200, approve_response.text

    return str(job.id)


# --- POST /jobs/resolve ------------------------------------------------------


async def test_resolve_job_creates_then_dedupes(client, seeded, auth_headers):
    body = {
        "url": "https://boards.greenhouse.io/acme/jobs/1",
        "title": "Backend Engineer",
        "company": "Acme Corp",
        "description": "Build things.",
    }

    first = await client.post("/api/v1/jobs/resolve", json=body, headers=auth_headers)
    assert first.status_code == 201, first.text
    job_id = first.json()["job"]["id"]

    second = await client.post("/api/v1/jobs/resolve", json=body, headers=auth_headers)
    assert second.status_code == 200
    assert second.json()["job"]["id"] == job_id


# --- POST /jobs/{id}/apply ---------------------------------------------------


async def test_apply_returns_412_without_active_resume_version(
    client, seeded, auth_headers, db_session
):
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/jobs/{job.id}/apply", json={}, headers=auth_headers
    )
    assert response.status_code == 412


async def test_apply_job_not_found_is_404(client, seeded, auth_headers):
    response = await client.post(
        f"/api/v1/jobs/{uuid4()}/apply", json={}, headers=auth_headers
    )
    assert response.status_code == 404


async def test_apply_returns_pending_application_with_context(
    client, seeded, auth_headers, db_session
):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)

    response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["application"]["status"] == "pending"
    assert body["application"]["job_id"] == job_id
    assert body["profile"]["full_name"] is not None
    assert body["resume_version"]["status"] == "active"


# --- POST /applications/{id}/report_outcome ----------------------------------


async def test_report_outcome_rejects_invalid_status(
    client, seeded, auth_headers, db_session
):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)
    apply_response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    application_id = apply_response.json()["application"]["id"]

    response = await client.post(
        f"/api/v1/applications/{application_id}/report_outcome",
        json={"status": "bogus"},
        headers=auth_headers,
    )
    assert response.status_code == 422


async def test_report_outcome_then_repeat_is_409(client, seeded, auth_headers, db_session):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)
    apply_response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    application_id = apply_response.json()["application"]["id"]

    first = await client.post(
        f"/api/v1/applications/{application_id}/report_outcome",
        json={"status": "ready_for_submit"},
        headers=auth_headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "ready_for_submit"

    second = await client.post(
        f"/api/v1/applications/{application_id}/report_outcome",
        json={"status": "ready_for_submit"},
        headers=auth_headers,
    )
    assert second.status_code == 409


# --- GET /applications/{id} ---------------------------------------------------


async def test_get_application_not_found_is_404(client, seeded, auth_headers):
    response = await client.get(
        f"/api/v1/applications/{uuid4()}", headers=auth_headers
    )
    assert response.status_code == 404


# --- POST /applications/{id}/confirm_submitted -------------------------------


async def test_confirm_submitted_requires_ready_for_submit(
    client, seeded, auth_headers, db_session
):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)
    apply_response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    application_id = apply_response.json()["application"]["id"]

    response = await client.post(
        f"/api/v1/applications/{application_id}/confirm_submitted", headers=auth_headers
    )
    assert response.status_code == 409


async def test_confirm_submitted_success(client, seeded, auth_headers, db_session):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)
    apply_response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    application_id = apply_response.json()["application"]["id"]

    await client.post(
        f"/api/v1/applications/{application_id}/report_outcome",
        json={"status": "ready_for_submit"},
        headers=auth_headers,
    )

    response = await client.post(
        f"/api/v1/applications/{application_id}/confirm_submitted", headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["status"] == "submitted"


# --- POST /applications/{id}/retry -------------------------------------------


async def test_retry_requires_needs_review_or_failed(
    client, seeded, auth_headers, db_session
):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)
    apply_response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    application_id = apply_response.json()["application"]["id"]

    response = await client.post(
        f"/api/v1/applications/{application_id}/retry", headers=auth_headers
    )
    assert response.status_code == 409


async def test_retry_resets_to_pending_and_increments_attempt_count(
    client, seeded, auth_headers, db_session
):
    job_id = await _create_job_with_active_resume(client, auth_headers, db_session)
    apply_response = await client.post(
        f"/api/v1/jobs/{job_id}/apply", json={}, headers=auth_headers
    )
    application_id = apply_response.json()["application"]["id"]

    await client.post(
        f"/api/v1/applications/{application_id}/report_outcome",
        json={"status": "needs_review", "reason": "unexpected field"},
        headers=auth_headers,
    )

    response = await client.post(
        f"/api/v1/applications/{application_id}/retry", headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending"
    assert body["attempt_count"] == 1
