from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.schemas.resume_document import ResumeDocument


class ResumeIngestResponse(BaseModel):
    baseline_resume_version_id: UUID
    chunk_count: int
    document: ResumeDocument


class ChunkResponse(BaseModel):
    id: UUID
    section: str
    content: str
    metadata: dict
    updated_at: datetime


class ChunkListResponse(BaseModel):
    items: list[ChunkResponse]
