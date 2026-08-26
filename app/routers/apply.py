from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.errors import NotFoundError
from app.models import Application, Job, Profile, ResumeVersion, User
from app.schemas.apply import (
    ApplicationResponse,
    ApplyRequest,
    ApplyResponse,
    JobResolveRequest,
    JobResolveResponse,
    ReportOutcomeRequest,
)
from app.schemas.jobs import JobResponse
from app.schemas.profile import ProfileResponse
from app.schemas.resume_document import ResumeDocument
from app.schemas.tailoring import ResumeVersionResponse
from app.services.apply.service import (
    confirm_submitted,
    report_outcome,
    resolve_job,
    retry_application,
    start_application,
)
from app.services.search.freshness import compute_freshness_lag_hours

router = APIRouter()


async def _get_profile_and_user(session: AsyncSession) -> tuple[Profile, User]:
    result = await session.execute(select(Profile, User).join(User, Profile.user_id == User.id))
    row = result.first()
    if row is None:
        # Should not happen post-boot: seed_if_needed() creates the pairing.
        raise NotFoundError("Profile not found")
    return row


def _job_to_response(job: Job) -> JobResponse:
    return JobResponse(
        id=job.id,
        source=job.source,
        external_id=job.external_id,
        title=job.title,
        company=job.company,
        location=job.location,
        is_remote=job.is_remote,
        url=job.url,
        description=job.description,
        posted_at=job.posted_at,
        discovered_at=job.discovered_at,
        fingerprint=job.fingerprint,
        match_score=job.match_score,
        freshness_lag_hours=compute_freshness_lag_hours(job.posted_at, job.discovered_at),
    )


def _profile_to_response(profile: Profile, user: User) -> ProfileResponse:
    return ProfileResponse(
        id=profile.id,
        user_id=user.id,
        email=user.email,
        full_name=profile.full_name,
        headline=profile.headline,
        location=profile.location,
        links=profile.links,
        skills=profile.skills,
        preferences=profile.preferences,
        updated_at=profile.updated_at,
    )


def _version_to_response(version: ResumeVersion) -> ResumeVersionResponse:
    return ResumeVersionResponse(
        id=version.id,
        job_id=version.job_id,
        status=version.status,
        content=ResumeDocument.model_validate(version.content),
        generation_meta=version.generation_meta,
        created_at=version.created_at,
    )


def _application_to_response(application: Application) -> ApplicationResponse:
    return ApplicationResponse(
        id=application.id,
        job_id=application.job_id,
        status=application.status,
        ats_type=application.ats_type,
        error=application.error,
        attempt_count=application.attempt_count,
        last_screenshot_uri=application.last_screenshot_uri,
        created_at=application.created_at,
        updated_at=application.updated_at,
    )


async def _get_application_or_404(session: AsyncSession, application_id: UUID) -> Application:
    application = await session.get(Application, application_id)
    if application is None:
        raise NotFoundError("Application not found")
    return application


@router.post("/jobs/resolve", response_model=JobResolveResponse)
async def resolve_job_endpoint(
    body: JobResolveRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> JobResolveResponse:
    job, created = await resolve_job(
        session,
        url=body.url,
        title=body.title,
        company=body.company,
        description=body.description,
    )
    response.status_code = 201 if created else 200
    return JobResolveResponse(job=_job_to_response(job))


@router.post("/jobs/{job_id}/apply", response_model=ApplyResponse, status_code=201)
async def apply_to_job(
    job_id: UUID,
    body: ApplyRequest,
    session: AsyncSession = Depends(get_db),
) -> ApplyResponse:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found")

    profile, user = await _get_profile_and_user(session)

    application, resume_version = await start_application(
        session, profile=profile, job=job, resume_version_id=body.resume_version_id
    )

    return ApplyResponse(
        application=_application_to_response(application),
        profile=_profile_to_response(profile, user),
        resume_version=_version_to_response(resume_version),
    )


@router.post(
    "/applications/{application_id}/report_outcome", response_model=ApplicationResponse
)
async def report_outcome_endpoint(
    application_id: UUID,
    body: ReportOutcomeRequest,
    session: AsyncSession = Depends(get_db),
) -> ApplicationResponse:
    application = await _get_application_or_404(session, application_id)
    application = await report_outcome(
        session,
        application,
        status=body.status,
        reason=body.reason,
        screenshot_b64=body.screenshot,
    )
    return _application_to_response(application)


@router.get("/applications/{application_id}", response_model=ApplicationResponse)
async def get_application(
    application_id: UUID, session: AsyncSession = Depends(get_db)
) -> ApplicationResponse:
    application = await _get_application_or_404(session, application_id)
    return _application_to_response(application)


@router.post("/applications/{application_id}/retry", response_model=ApplicationResponse)
async def retry_application_endpoint(
    application_id: UUID, session: AsyncSession = Depends(get_db)
) -> ApplicationResponse:
    application = await _get_application_or_404(session, application_id)
    application = await retry_application(session, application)
    return _application_to_response(application)


@router.post(
    "/applications/{application_id}/confirm_submitted", response_model=ApplicationResponse
)
async def confirm_submitted_endpoint(
    application_id: UUID, session: AsyncSession = Depends(get_db)
) -> ApplicationResponse:
    application = await _get_application_or_404(session, application_id)
    application = await confirm_submitted(session, application)
    return _application_to_response(application)
