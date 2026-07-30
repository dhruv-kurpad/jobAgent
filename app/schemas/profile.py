from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class ProfileResponse(BaseModel):
    id: UUID
    user_id: UUID
    email: str
    full_name: str
    headline: str
    location: str | None
    links: dict
    skills: list[str]
    preferences: dict
    updated_at: datetime


class ProfileUpdate(BaseModel):
    full_name: str | None = None
    headline: str | None = None
    location: str | None = None
    links: dict | None = None
    skills: list[str] | None = None
    preferences: dict | None = None
