from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.errors import NotFoundError, ValidationAppError
from app.models import Profile, ResumeChunk, User
from app.schemas.profile import ProfileResponse, ProfileUpdate
from app.schemas.resume import ChunkListResponse, ChunkResponse, ResumeIngestResponse
from app.services.embeddings import EmbeddingClient, get_embedding_client
from app.services.events import emit_event
from app.services.resume_ingest import ingest_resume
from app.services.resume_parser import parse_resume

router = APIRouter()


async def _get_profile_and_user(session: AsyncSession) -> tuple[Profile, User]:
    result = await session.execute(select(Profile, User).join(User, Profile.user_id == User.id))
    row = result.first()
    if row is None:
        # Should not happen post-boot: seed_if_needed() creates the pairing.
        raise NotFoundError("Profile not found")
    return row


def _to_response(profile: Profile, user: User) -> ProfileResponse:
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


@router.get("/profiles/me", response_model=ProfileResponse)
async def get_profile(session: AsyncSession = Depends(get_db)) -> ProfileResponse:
    profile, user = await _get_profile_and_user(session)
    return _to_response(profile, user)


@router.put("/profiles/me", response_model=ProfileResponse)
async def update_profile(
    body: ProfileUpdate, session: AsyncSession = Depends(get_db)
) -> ProfileResponse:
    profile, user = await _get_profile_and_user(session)

    updates = body.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(profile, field, value)
    profile.updated_at = datetime.now(UTC)

    await emit_event(session, "profile.updated", "profile", profile.id, payload=updates)
    await session.commit()

    return _to_response(profile, user)


@router.post("/profiles/me/resume", response_model=ResumeIngestResponse)
async def ingest_resume_endpoint(
    file: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    session: AsyncSession = Depends(get_db),
    embedding_client: EmbeddingClient = Depends(get_embedding_client),
) -> ResumeIngestResponse:
    if bool(file) == bool(text):
        raise ValidationAppError("Provide exactly one of `file` or `text`")

    profile, _ = await _get_profile_and_user(session)

    raw_bytes = await file.read() if file else None
    filename = file.filename if file else None
    doc = parse_resume(filename, raw_bytes, text)

    result = await ingest_resume(session, profile.id, doc, embedding_client)

    return ResumeIngestResponse(
        baseline_resume_version_id=result.version.id,
        chunk_count=result.chunk_count,
        document=doc,
    )


@router.get("/profiles/me/chunks", response_model=ChunkListResponse)
async def list_chunks(
    section: str | None = None, session: AsyncSession = Depends(get_db)
) -> ChunkListResponse:
    profile, _ = await _get_profile_and_user(session)

    stmt = select(ResumeChunk).where(ResumeChunk.profile_id == profile.id)
    if section is not None:
        stmt = stmt.where(ResumeChunk.section == section)
    result = await session.execute(stmt)

    items = [
        ChunkResponse(
            id=chunk.id,
            section=chunk.section,
            content=chunk.content,
            metadata=chunk.chunk_metadata,
            updated_at=chunk.updated_at,
        )
        for chunk in result.scalars()
    ]
    return ChunkListResponse(items=items)
