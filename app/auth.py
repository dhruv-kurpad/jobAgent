import secrets

from fastapi import Header

from app.config import get_settings
from app.errors import UnauthorizedError


async def require_api_key(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError()
    token = authorization.removeprefix("Bearer ")
    if not secrets.compare_digest(token, get_settings().app_api_key):
        raise UnauthorizedError()
