from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.jobs import JobResponse
from app.schemas.profile import ProfileResponse
from app.schemas.tailoring import ResumeVersionResponse


class JobResolveRequest(BaseModel):
    url: str
    title: str
    company: str
    description: str


class JobResolveResponse(BaseModel):
    job: JobResponse


class ApplyRequest(BaseModel):
    resume_version_id: UUID | None = None


class ApplicationResponse(BaseModel):
    id: UUID
    job_id: UUID
    status: str
    ats_type: str
    error: str | None
    attempt_count: int
    last_screenshot_uri: str | None
    created_at: datetime
    updated_at: datetime


class ApplyResponse(BaseModel):
    application: ApplicationResponse
    profile: ProfileResponse
    resume_version: ResumeVersionResponse


class ReportOutcomeRequest(BaseModel):
    status: Literal["ready_for_submit", "needs_review", "failed"]
    reason: str | None = None
    screenshot: str | None = None
