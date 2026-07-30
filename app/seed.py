from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Profile, User


async def seed_if_needed(session: AsyncSession) -> None:
    user_count = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    if user_count > 0:
        return

    settings = get_settings()
    user = User(email=settings.seed_user_email)
    session.add(user)
    await session.flush()

    session.add(
        Profile(
            user_id=user.id,
            full_name="",
            headline="",
            links={},
            skills=[],
            preferences={},
        )
    )
    await session.commit()
