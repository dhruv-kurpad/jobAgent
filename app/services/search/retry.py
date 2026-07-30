import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")

DEFAULT_DELAYS_SECONDS: tuple[float, ...] = (2, 8, 30)


async def with_retries(
    fn: Callable[[], Awaitable[T]],
    attempts: int = 3,
    delays: tuple[float, ...] = DEFAULT_DELAYS_SECONDS,
) -> T:
    """Exponential backoff for transient adapter failures (spec.md §7.2/§11):
    up to `attempts` tries. Re-raises the last exception once exhausted so the
    caller (app.services.search.run) can isolate the failing adapter — emit
    search.adapter.failed and continue the run — without this helper knowing
    anything about adapters or events."""
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            return await fn()
        except Exception as exc:  # noqa: BLE001 - broad on purpose, caller isolates
            last_exc = exc
            if attempt < attempts - 1:
                await asyncio.sleep(delays[attempt])
    assert last_exc is not None
    raise last_exc
