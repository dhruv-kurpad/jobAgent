import uuid
from datetime import datetime

from sqlalchemy import Float, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("source", "external_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    external_id: Mapped[str] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(nullable=False)
    title: Mapped[str] = mapped_column(nullable=False)
    company: Mapped[str] = mapped_column(nullable=False)
    location: Mapped[str | None] = mapped_column(nullable=True)
    is_remote: Mapped[bool] = mapped_column(nullable=False, server_default=text("false"))
    url: Mapped[str] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
    fingerprint: Mapped[str] = mapped_column(nullable=False, unique=True)
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=text("now()"))
