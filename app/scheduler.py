from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import get_settings
from app.db import async_session_factory
from app.services.search.run import build_adapters, run_search

_scheduler: AsyncIOScheduler | None = None


async def _scheduled_run() -> None:
    async with async_session_factory() as session:
        await run_search(session, build_adapters(), get_settings().match_threshold)


def start_scheduler() -> AsyncIOScheduler | None:
    """Starts the 1-hour poll loop iff SEARCH_SCHEDULER_ENABLED=true
    (specs/search.md 'Dev scheduling (resolved)') — defaults to false in dev so
    `uvicorn --reload` doesn't silently poll live Remotive/Greenhouse APIs in
    the background. `POST /search/run` works regardless of this flag, and
    drives the same `run_search` function as this scheduled job — no
    duplicated run logic between the two triggers."""
    global _scheduler
    if not get_settings().search_scheduler_enabled:
        return None

    scheduler = AsyncIOScheduler()
    scheduler.add_job(_scheduled_run, "interval", hours=1, id="search_run")
    scheduler.start()
    _scheduler = scheduler
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
