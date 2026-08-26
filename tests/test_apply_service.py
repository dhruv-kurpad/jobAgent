import base64
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.errors import ConflictError, PreconditionFailedError, ValidationAppError
from app.models import Application, Job, Profile, ResumeVersion
from app.services.apply import media as media_module
from app.services.apply.service import (
    confirm_submitted,
    identify_ats_from_url,
    report_outcome,
    resolve_job,
    retry_application,
    start_application,
)

pytestmark = pytest.mark.anyio


def test_identify_ats_from_url_known_hosts():
    assert identify_ats_from_url("https://boards.greenhouse.io/acme/jobs/1") == "greenhouse"
    assert identify_ats_from_url("https://acme.myworkday.com/careers/job/1") == "workday"
    assert identify_ats_from_url("https://jobs.lever.co/acme/1") == "lever"


def test_identify_ats_from_url_matches_other_greenhouse_subdomains():
    # Greenhouse serves job boards from more than one subdomain — this is a
    # regression test for a real miss (job-boards.greenhouse.io wasn't matched
    # when only boards.greenhouse.io was checked).
    assert (
        identify_ats_from_url("https://job-boards.greenhouse.io/foxholetechnology/jobs/1")
        == "greenhouse"
    )


def test_identify_ats_from_url_unknown():
    assert identify_ats_from_url("https://acme.example.com/careers/1") == "unknown"


async def test_resolve_job_creates_manual_job_on_miss(seeded, db_session):
    job, created = await resolve_job(
        db_session,
        url="https://boards.greenhouse.io/acme/jobs/42",
        title="Backend Engineer",
        company="Acme Corp",
        description="Build things.",
    )

    assert created is True
    assert job.source == "manual"
    assert job.id is not None


async def test_resolve_job_returns_existing_job_on_fingerprint_hit(seeded, db_session):
    first, created_first = await resolve_job(
        db_session,
        url="https://boards.greenhouse.io/acme/jobs/42",
        title="Backend Engineer",
        company="Acme Corp",
        description="Build things.",
    )
    second, created_second = await resolve_job(
        db_session,
        url="https://boards.greenhouse.io/acme/jobs/42",
        title="Backend Engineer",
        company="Acme Corp",
        description="Build things.",
    )

    assert created_first is True
    assert created_second is False
    assert second.id == first.id


def _make_job(**overrides) -> Job:
    unique = uuid4().hex
    defaults = dict(
        external_id=f"ext-{unique}",
        source="manual",
        title="Backend Engineer",
        company="Acme Corp",
        location=None,
        is_remote=False,
        url=f"https://boards.greenhouse.io/acme/jobs/{unique}",
        description="Build things.",
        fingerprint=f"fp-{unique}",
        raw={},
    )
    defaults.update(overrides)
    return Job(**defaults)


async def _make_persisted_application(db_session, status: str, attempt_count: int = 0) -> Application:
    """Applications carry NOT NULL FKs to jobs/profiles/resume_versions, so any
    test that lets the service layer commit needs real related rows, not
    random UUIDs, or the commit fails on a foreign-key violation."""
    profile = (await db_session.execute(select(Profile))).scalar_one()
    job = _make_job()
    db_session.add(job)
    await db_session.flush()

    resume_version = ResumeVersion(
        profile_id=profile.id, job_id=job.id, content={}, status="active"
    )
    db_session.add(resume_version)
    await db_session.flush()

    application = Application(
        job_id=job.id,
        profile_id=profile.id,
        resume_version_id=resume_version.id,
        status=status,
        attempt_count=attempt_count,
    )
    db_session.add(application)
    await db_session.flush()
    return application


async def test_start_application_requires_active_resume_version(seeded, db_session):
    profile = (await db_session.execute(select(Profile))).scalar_one()
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    with pytest.raises(PreconditionFailedError):
        await start_application(
            db_session, profile=profile, job=job, resume_version_id=None
        )


async def test_report_outcome_rejects_unknown_status(seeded, db_session):
    application = Application(
        job_id=uuid4(), profile_id=uuid4(), resume_version_id=uuid4(), status="pending"
    )
    with pytest.raises(ValidationAppError):
        await report_outcome(
            db_session, application, status="bogus", reason=None, screenshot_b64=None
        )


async def test_report_outcome_rejects_non_pending_application(seeded, db_session):
    application = Application(
        job_id=uuid4(),
        profile_id=uuid4(),
        resume_version_id=uuid4(),
        status="ready_for_submit",
    )
    with pytest.raises(ConflictError):
        await report_outcome(
            db_session,
            application,
            status="needs_review",
            reason="unexpected field",
            screenshot_b64=None,
        )


async def test_report_outcome_transitions_to_ready_for_submit(seeded, db_session):
    application = await _make_persisted_application(db_session, status="pending")

    result = await report_outcome(
        db_session, application, status="ready_for_submit", reason=None, screenshot_b64=None
    )

    assert result.status == "ready_for_submit"
    assert result.error is None


async def test_report_outcome_saves_screenshot(seeded, db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(
        media_module,
        "get_settings",
        lambda: SimpleNamespace(media_backend="local", media_root=str(tmp_path)),
    )

    application = await _make_persisted_application(db_session, status="pending")

    tiny_png = base64.b64encode(b"not-a-real-png").decode()
    result = await report_outcome(
        db_session,
        application,
        status="needs_review",
        reason="unexpected field",
        screenshot_b64=tiny_png,
    )

    assert result.last_screenshot_uri is not None
    assert (tmp_path / "applications").exists()


async def test_retry_requires_needs_review_or_failed(seeded, db_session):
    application = Application(
        job_id=uuid4(), profile_id=uuid4(), resume_version_id=uuid4(), status="pending"
    )
    with pytest.raises(ConflictError):
        await retry_application(db_session, application)


async def test_retry_resets_to_pending_and_increments_attempt_count(seeded, db_session):
    application = await _make_persisted_application(
        db_session, status="failed", attempt_count=1
    )

    result = await retry_application(db_session, application)

    assert result.status == "pending"
    assert result.attempt_count == 2


async def test_confirm_submitted_requires_ready_for_submit(seeded, db_session):
    application = Application(
        job_id=uuid4(), profile_id=uuid4(), resume_version_id=uuid4(), status="pending"
    )
    with pytest.raises(ConflictError):
        await confirm_submitted(db_session, application)


async def test_confirm_submitted_transitions_to_submitted(seeded, db_session):
    application = await _make_persisted_application(db_session, status="ready_for_submit")

    result = await confirm_submitted(db_session, application)

    assert result.status == "submitted"
