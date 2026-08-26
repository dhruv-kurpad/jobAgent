from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Response, status

from app.auth import require_api_key
from app.db import async_session_factory, engine, ping_db
from app.errors import register_error_handlers
from app.routers import apply, jobs, profiles, tailoring
from app.scheduler import start_scheduler, stop_scheduler
from app.seed import seed_if_needed


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with async_session_factory() as session:
        await seed_if_needed(session)
    start_scheduler()
    yield
    stop_scheduler()
    await engine.dispose()


app = FastAPI(lifespan=lifespan)
register_error_handlers(app)

api_router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_api_key)])
api_router.include_router(profiles.router)
api_router.include_router(jobs.router)
api_router.include_router(tailoring.router)
api_router.include_router(apply.router)
app.include_router(api_router)


@app.get("/health")
async def health(response: Response) -> dict[str, str]:
    if await ping_db():
        return {"status": "ok", "db": "ok"}
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "degraded", "db": "error"}
