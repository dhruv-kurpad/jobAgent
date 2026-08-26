from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ConflictError, NotFoundError, PreconditionFailedError, ValidationAppError
from app.models import Application, Job, Profile, ResumeVersion
from app.services.apply.media import save_screenshot
from app.services.events import emit_event
from app.services.search.fingerprint import compute_fingerprint

_ATS_HOSTS = {
    # Base domains, not specific subdomains: Greenhouse serves job boards from
    # more than one subdomain (boards.greenhouse.io, job-boards.greenhouse.io),
    # and matching only one caused the extension to silently miss the other.
    "greenhouse.io": "greenhouse",
    "myworkday.com": "workday",
    "lever.co": "lever",
    "ashbyhq.com": "ashby",
}

_OUTCOME_STATUSES = {"ready_for_submit", "needs_review", "failed"}
_OUTCOME_EVENTS = {
    "ready_for_submit": "apply.ready_for_submit",
    "needs_review": "apply.needs_review",
    "failed": "apply.failed",
}


def identify_ats_from_url(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    for known_host, ats_type in _ATS_HOSTS.items():
        if host == known_host or host.endswith(f".{known_host}"):
            return ats_type
    return "unknown"


async def resolve_job(
    session: AsyncSession, *, url: str, title: str, company: str, description: str
) -> tuple[Job, bool]:
    """Lookup-or-create by fingerprint for a URL the Search agent never saw
    (specs/search.md's dedup logic, reused with source="manual"). Returns
    (job, created)."""
    fingerprint = compute_fingerprint("manual", company, title, url)

    existing = (
        await session.execute(select(Job).where(Job.fingerprint == fingerprint))
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    job = Job(
        external_id=fingerprint,
        source="manual",
        title=title,
        company=company,
        location=None,
        is_remote=False,
        url=url,
        description=description,
        posted_at=None,
        fingerprint=fingerprint,
        raw={},
    )
    session.add(job)
    await session.flush()
    await session.commit()
    return job, True


async def _resolve_active_resume_version(
    session: AsyncSession, profile: Profile, job: Job, resume_version_id: UUID | None
) -> ResumeVersion:
    if resume_version_id is not None:
        version = await session.get(ResumeVersion, resume_version_id)
        if version is None:
            raise NotFoundError("Resume version not found")
        if version.status != "active":
            raise PreconditionFailedError("Resume version is not active")
        return version

    stmt = select(ResumeVersion).where(
        ResumeVersion.profile_id == profile.id,
        ResumeVersion.job_id == job.id,
        ResumeVersion.status == "active",
    )
    version = (await session.execute(stmt)).scalar_one_or_none()
    if version is None:
        raise PreconditionFailedError("No active resume version exists for this job")
    return version


async def start_application(
    session: AsyncSession, *, profile: Profile, job: Job, resume_version_id: UUID | None
) -> tuple[Application, ResumeVersion]:
    resume_version = await _resolve_active_resume_version(
        session, profile, job, resume_version_id
    )

    application = Application(
        job_id=job.id,
        profile_id=profile.id,
        resume_version_id=resume_version.id,
        status="pending",
        ats_type=identify_ats_from_url(job.url),
    )
    session.add(application)
    await session.flush()

    await emit_event(session, "apply.pending", "application", application.id)
    await session.commit()

    return application, resume_version


async def report_outcome(
    session: AsyncSession,
    application: Application,
    *,
    status: str,
    reason: str | None,
    screenshot_b64: str | None,
) -> Application:
    if status not in _OUTCOME_STATUSES:
        raise ValidationAppError("status must be one of: " + ", ".join(sorted(_OUTCOME_STATUSES)))
    if application.status != "pending":
        raise ConflictError("Application is not pending an outcome")

    if screenshot_b64 is not None:
        application.last_screenshot_uri = save_screenshot(screenshot_b64, application.id)

    application.status = status
    application.error = reason if status in ("needs_review", "failed") else None

    payload = {"reason": reason} if reason else {}
    await emit_event(session, _OUTCOME_EVENTS[status], "application", application.id, payload)
    await session.commit()

    return application


async def retry_application(session: AsyncSession, application: Application) -> Application:
    if application.status not in ("needs_review", "failed"):
        raise ConflictError("Application is not in a retryable state")

    application.status = "pending"
    application.attempt_count += 1

    await emit_event(session, "apply.retry_requested", "application", application.id)
    await session.commit()

    return application


async def confirm_submitted(session: AsyncSession, application: Application) -> Application:
    if application.status != "ready_for_submit":
        raise ConflictError("Application is not ready for submit")

    application.status = "submitted"

    await emit_event(session, "apply.submitted", "application", application.id)
    await session.commit()

    return application
