from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.errors import NotFoundError
from app.models import Job, Profile, ResumeVersion, User
from app.schemas.resume_document import ResumeDocument
from app.schemas.tailoring import (
    DiffResponse,
    RejectRequest,
    ResumeVersionResponse,
    TailorRequest,
    TailorResponse,
)
from app.services.embeddings import EmbeddingClient, get_embedding_client
from app.services.llm import LLMClient, get_llm_client
from app.services.resume_render import structured_diff, unified_diff
from app.services.tailoring import (
    approve_resume_version,
    reject_resume_version,
    resolve_diff_target,
    tailor_resume,
)

router = APIRouter()


async def _get_profile_and_user(session: AsyncSession) -> tuple[Profile, User]:
    result = await session.execute(select(Profile, User).join(User, Profile.user_id == User.id))
    row = result.first()
    if row is None:
        # Should not happen post-boot: seed_if_needed() creates the pairing.
        raise NotFoundError("Profile not found")
    return row


def _to_response(version: ResumeVersion) -> ResumeVersionResponse:
    return ResumeVersionResponse(
        id=version.id,
        job_id=version.job_id,
        status=version.status,
        content=ResumeDocument.model_validate(version.content),
        generation_meta=version.generation_meta,
        created_at=version.created_at,
    )


async def _get_version_or_404(session: AsyncSession, version_id: UUID) -> ResumeVersion:
    version = await session.get(ResumeVersion, version_id)
    if version is None:
        raise NotFoundError("Resume version not found")
    return version


@router.post("/jobs/{job_id}/tailor", response_model=TailorResponse, status_code=201)
async def tailor_job(
    job_id: UUID,
    body: TailorRequest,
    session: AsyncSession = Depends(get_db),
    embedding_client: EmbeddingClient = Depends(get_embedding_client),
    llm_client: LLMClient = Depends(get_llm_client),
) -> TailorResponse:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found")

    profile, _ = await _get_profile_and_user(session)

    version = await tailor_resume(
        session,
        profile=profile,
        job=job,
        mode=body.mode,
        top_k=body.top_k,
        embedding_client=embedding_client,
        llm_client=llm_client,
    )

    return TailorResponse(resume_version=_to_response(version))


@router.get("/resume-versions/{version_id}", response_model=ResumeVersionResponse)
async def get_resume_version(
    version_id: UUID, session: AsyncSession = Depends(get_db)
) -> ResumeVersionResponse:
    version = await _get_version_or_404(session, version_id)
    return _to_response(version)


@router.get("/resume-versions/{version_id}/diff", response_model=DiffResponse)
async def diff_resume_version(
    version_id: UUID, against: str = "baseline", session: AsyncSession = Depends(get_db)
) -> DiffResponse:
    version = await _get_version_or_404(session, version_id)
    target = await resolve_diff_target(session, version, against)

    before_doc = ResumeDocument.model_validate(target.content)
    after_doc = ResumeDocument.model_validate(version.content)

    return DiffResponse(
        against_version_id=target.id,
        unified_diff=unified_diff(before_doc, after_doc),
        structured_diff=structured_diff(before_doc, after_doc),
    )


@router.post("/resume-versions/{version_id}/approve", response_model=ResumeVersionResponse)
async def approve_resume_version_endpoint(
    version_id: UUID, session: AsyncSession = Depends(get_db)
) -> ResumeVersionResponse:
    version = await _get_version_or_404(session, version_id)
    version = await approve_resume_version(session, version)
    return _to_response(version)


@router.post("/resume-versions/{version_id}/reject", response_model=ResumeVersionResponse)
async def reject_resume_version_endpoint(
    version_id: UUID,
    body: RejectRequest | None = None,
    session: AsyncSession = Depends(get_db),
) -> ResumeVersionResponse:
    version = await _get_version_or_404(session, version_id)
    reason = body.reason if body else None
    version = await reject_resume_version(session, version, reason)
    return _to_response(version)
