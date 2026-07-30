from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class JobResponse(BaseModel):
    id: UUID
    source: str
    external_id: str
    title: str
    company: str
    location: str | None
    is_remote: bool
    url: str
    description: str
    posted_at: datetime | None
    discovered_at: datetime
    fingerprint: str
    match_score: float | None
    freshness_lag_hours: float | None


class JobDetailResponse(JobResponse):
    raw: dict


class JobListResponse(BaseModel):
    items: list[JobResponse]
    next_cursor: str | None


class SearchRunRequest(BaseModel):
    adapters: list[str] | None = None


class SearchRunResponse(BaseModel):
    run_id: UUID
    status: str
