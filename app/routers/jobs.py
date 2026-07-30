import base64
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import async_session_factory, get_db
from app.errors import NotFoundError, ValidationAppError
from app.models import Job
from app.schemas.jobs import (
    JobDetailResponse,
    JobListResponse,
    JobResponse,
    SearchRunRequest,
    SearchRunResponse,
)
from app.services.search.adapters.base import JobSourceAdapter
from app.services.search.freshness import compute_freshness_lag_hours
from app.services.search.run import build_adapters, run_search

router = APIRouter()

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def _encode_cursor(discovered_at: datetime, job_id: UUID) -> str:
    raw = f"{discovered_at.isoformat()}|{job_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        iso_part, id_part = raw.split("|", 1)
        return datetime.fromisoformat(iso_part), UUID(id_part)
    except Exception as exc:
        raise ValidationAppError("Invalid cursor") from exc


def _to_response(job: Job) -> JobResponse:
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


@router.get("/jobs", response_model=JobListResponse)
async def list_jobs(
    since: datetime | None = None,
    source: str | None = None,
    q: str | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> JobListResponse:
    limit = max(1, min(limit, MAX_LIMIT))

    stmt = select(Job)
    if since is not None:
        stmt = stmt.where(Job.discovered_at >= since)
    if source is not None:
        stmt = stmt.where(Job.source == source)
    if q is not None:
        like = f"%{q}%"
        stmt = stmt.where(
            or_(Job.title.ilike(like), Job.company.ilike(like), Job.description.ilike(like))
        )
    if cursor is not None:
        cursor_discovered_at, cursor_id = _decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                Job.discovered_at < cursor_discovered_at,
                and_(Job.discovered_at == cursor_discovered_at, Job.id < cursor_id),
            )
        )

    stmt = stmt.order_by(Job.discovered_at.desc(), Job.id.desc()).limit(limit + 1)
    rows = list((await session.execute(stmt)).scalars())

    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = _encode_cursor(last.discovered_at, last.id)

    return JobListResponse(items=[_to_response(job) for job in rows], next_cursor=next_cursor)


@router.get("/jobs/{job_id}", response_model=JobDetailResponse)
async def get_job(job_id: UUID, session: AsyncSession = Depends(get_db)) -> JobDetailResponse:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    return JobDetailResponse(**_to_response(job).model_dump(), raw=job.raw)


@router.post("/search/run", status_code=202, response_model=SearchRunResponse)
async def start_search_run(
    background_tasks: BackgroundTasks,
    body: SearchRunRequest | None = None,
) -> SearchRunResponse:
    settings = get_settings()
    adapters = build_adapters(body.adapters if body else None)
    run_id = uuid4()

    background_tasks.add_task(_run_in_background, adapters, settings.match_threshold, run_id)

    return SearchRunResponse(run_id=run_id, status="started")


async def _run_in_background(
    adapters: list[JobSourceAdapter], match_threshold: float, run_id: UUID
) -> None:
    # Own session, not the request-scoped one: the request/response cycle
    # ends (202 returned) before this coroutine necessarily finishes.
    async with async_session_factory() as session:
        await run_search(session, adapters, match_threshold, run_id=run_id)
