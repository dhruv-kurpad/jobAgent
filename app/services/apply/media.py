import base64
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from app.config import get_settings
from app.errors import AppError


def save_screenshot(base64_data: str, application_id: UUID) -> str:
    """Persists a report_outcome screenshot and returns a URI for
    applications.last_screenshot_uri. `local` writes under MEDIA_ROOT; there's
    no HTTP static-file server exposing these yet, so the "URI" is a plain
    filesystem path (spec.md §5: local dev only, no bucket yet)."""
    settings = get_settings()

    if settings.media_backend == "local":
        directory = Path(settings.media_root) / "applications" / str(application_id)
        directory.mkdir(parents=True, exist_ok=True)
        filename = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}.png"
        path = directory / filename
        path.write_bytes(base64.b64decode(base64_data))
        return str(path)

    if settings.media_backend == "s3":
        raise AppError(501, "not_implemented", "s3 media backend is not implemented yet")

    raise AppError(500, "invalid_config", f"Unknown MEDIA_BACKEND: {settings.media_backend}")
