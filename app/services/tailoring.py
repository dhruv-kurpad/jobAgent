import time
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.errors import ConflictError, PreconditionFailedError, ValidationAppError
from app.models import Job, Profile, ResumeChunk, ResumeVersion
from app.schemas.resume_document import ResumeDocument
from app.services import tailoring_prompts
from app.services.embeddings import EmbeddingClient
from app.services.events import emit_event
from app.services.llm import LLMClient, estimate_cost_usd
from app.services.retrieval import find_similar_chunks

MANDATORY_SECTIONS = ("summary", "skills")


async def select_chunks_for_tailoring(
    session: AsyncSession, profile_id: UUID, query_embedding: list[float], top_k: int
) -> tuple[list[ResumeChunk], int]:
    """Returns (chunks_to_use, mandatory_chunk_count).

    Fetches ALL resume_chunks with section in ('summary', 'skills') unconditionally
    (mandatory). Fills any remaining slots up to top_k via find_similar_chunks'
    cosine ordering over the rest, excluding chunk ids already in the mandatory set.
    If mandatory alone exceeds top_k, returns all of them anyway (no truncation) —
    the caller records this overage in generation_meta.
    """
    stmt = select(ResumeChunk).where(
        ResumeChunk.profile_id == profile_id,
        ResumeChunk.section.in_(MANDATORY_SECTIONS),
    )
    mandatory = list((await session.execute(stmt)).scalars())
    mandatory_count = len(mandatory)

    if top_k <= mandatory_count:
        return mandatory, mandatory_count

    mandatory_ids = {c.id for c in mandatory}
    remaining_slots = top_k - mandatory_count
    candidates = await find_similar_chunks(
        session, profile_id, query_embedding, top_k + mandatory_count
    )
    filled = [c for c in candidates if c.id not in mandatory_ids][:remaining_slots]

    return mandatory + filled, mandatory_count


async def _generate_with_retry(
    llm_client: LLMClient, system: str, user: str, output_model: type[ResumeDocument]
):
    try:
        return await llm_client.generate(system=system, user=user, output_model=output_model)
    except Exception as exc:
        retry_user = (
            f"{user}\n\nYour previous response was invalid: {exc}. "
            "Please try again, returning only a valid ResumeDocument."
        )
        return await llm_client.generate(
            system=system, user=retry_user, output_model=output_model
        )


async def tailor_resume(
    session: AsyncSession,
    *,
    profile: Profile,
    job: Job,
    mode: str,
    top_k: int,
    embedding_client: EmbeddingClient,
    llm_client: LLMClient,
) -> ResumeVersion:
    settings = get_settings()

    if mode == "retrieval":
        chunk_count_stmt = select(ResumeChunk.id).where(ResumeChunk.profile_id == profile.id)
        has_chunks = (await session.execute(chunk_count_stmt)).first() is not None
        if not has_chunks:
            raise PreconditionFailedError("No resume chunks found for this profile")

        query_vectors = await embedding_client.embed([job.description])
        query_embedding = query_vectors[0]

        chunks, mandatory_count = await select_chunks_for_tailoring(
            session, profile.id, query_embedding, top_k
        )

        system, user = tailoring_prompts.build_retrieval_prompt(profile, chunks, job)

        start = time.monotonic()
        result = await _generate_with_retry(llm_client, system, user, ResumeDocument)
        latency_ms = int((time.monotonic() - start) * 1000)

        generation_meta = {
            "mode": "retrieval",
            "model": result.model,
            "embedding_model": settings.embedding_model,
            "retrieved_chunk_ids": [str(c.id) for c in chunks],
            "mandatory_chunk_count": mandatory_count,
            "top_k_requested": top_k,
            "latency_ms": latency_ms,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "estimated_cost_usd": estimate_cost_usd(
                result.model, result.input_tokens, result.output_tokens
            ),
            "prompt_version": tailoring_prompts.PROMPT_VERSION,
        }
        event_kind = "resume.tailored"

    elif mode == "naive":
        baseline_stmt = select(ResumeVersion).where(
            ResumeVersion.profile_id == profile.id,
            ResumeVersion.job_id.is_(None),
            ResumeVersion.status == "active",
        )
        baseline = (await session.execute(baseline_stmt)).scalar_one_or_none()
        if baseline is None:
            raise PreconditionFailedError("No baseline resume found for this profile")

        baseline_doc = ResumeDocument.model_validate(baseline.content)
        system, user = tailoring_prompts.build_naive_prompt(profile, baseline_doc, job)

        start = time.monotonic()
        result = await _generate_with_retry(llm_client, system, user, ResumeDocument)
        latency_ms = int((time.monotonic() - start) * 1000)

        generation_meta = {
            "mode": "naive",
            "model": result.model,
            "embedding_model": None,
            "retrieved_chunk_ids": [],
            "latency_ms": latency_ms,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "estimated_cost_usd": estimate_cost_usd(
                result.model, result.input_tokens, result.output_tokens
            ),
            "prompt_version": tailoring_prompts.PROMPT_VERSION,
        }
        event_kind = "resume.tailored_naive"

    else:
        raise ValidationAppError("mode must be 'retrieval' or 'naive'")

    version = ResumeVersion(
        profile_id=profile.id,
        job_id=job.id,
        content=result.parsed.model_dump(),
        status="pending_approval",
        generation_meta=generation_meta,
    )
    session.add(version)
    await session.flush()

    await emit_event(
        session, event_kind, "resume_version", version.id, payload={"job_id": str(job.id)}
    )
    await session.commit()

    return version


async def approve_resume_version(session: AsyncSession, version: ResumeVersion) -> ResumeVersion:
    if version.status != "pending_approval":
        raise ConflictError("Resume version is not pending approval")

    demote_stmt = select(ResumeVersion).where(
        ResumeVersion.profile_id == version.profile_id,
        ResumeVersion.job_id == version.job_id,
        ResumeVersion.status == "active",
        ResumeVersion.id != version.id,
    )
    for other in (await session.execute(demote_stmt)).scalars():
        other.status = "rejected"

    version.status = "active"

    await emit_event(session, "resume.approved", "resume_version", version.id)
    await session.commit()

    return version


async def reject_resume_version(
    session: AsyncSession, version: ResumeVersion, reason: str | None
) -> ResumeVersion:
    version.status = "rejected"

    payload = {"reason": reason} if reason else {}
    await emit_event(session, "resume.rejected", "resume_version", version.id, payload=payload)
    await session.commit()

    return version


async def resolve_diff_target(
    session: AsyncSession, version: ResumeVersion, against: str
) -> ResumeVersion:
    if against == "baseline":
        stmt = select(ResumeVersion).where(
            ResumeVersion.profile_id == version.profile_id,
            ResumeVersion.job_id.is_(None),
            ResumeVersion.status == "active",
        )
        target = (await session.execute(stmt)).scalar_one_or_none()
        if target is None:
            raise PreconditionFailedError("No baseline resume version exists for this profile")
        return target

    if against == "active":
        stmt = select(ResumeVersion).where(
            ResumeVersion.profile_id == version.profile_id,
            ResumeVersion.job_id == version.job_id,
            ResumeVersion.status == "active",
        )
        target = (await session.execute(stmt)).scalar_one_or_none()
        if target is None:
            raise PreconditionFailedError("No active resume version exists for this job")
        return target

    raise ValidationAppError("against must be 'baseline' or 'active'")
