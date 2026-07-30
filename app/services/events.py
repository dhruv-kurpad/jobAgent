from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event


async def emit_event(
    session: AsyncSession,
    kind: str,
    entity_type: str,
    entity_id: UUID,
    payload: dict | None = None,
) -> None:
    session.add(
        Event(kind=kind, entity_type=entity_type, entity_id=entity_id, payload=payload or {})
    )
