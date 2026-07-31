from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.resume_document import ResumeDocument


class TailorRequest(BaseModel):
    mode: Literal["retrieval", "naive"] = "retrieval"
    top_k: int = 8


class ResumeVersionResponse(BaseModel):
    id: UUID
    job_id: UUID | None
    status: str
    content: ResumeDocument
    generation_meta: dict
    created_at: datetime


class TailorResponse(BaseModel):
    resume_version: ResumeVersionResponse


class DiffResponse(BaseModel):
    against_version_id: UUID
    unified_diff: str
    structured_diff: dict


class RejectRequest(BaseModel):
    reason: str | None = None
