from datetime import datetime
from typing import Protocol, TypedDict


class RawPosting(TypedDict):
    """Adapter-normalized shape for one job posting. Adapters do not compute
    fingerprints or dedup — that's centralized in app.services.search.fingerprint
    and app.services.search.run, so every adapter's output is treated uniformly."""

    external_id: str
    source: str
    title: str
    company: str
    location: str | None
    is_remote: bool
    url: str
    description: str
    posted_at: datetime | None
    raw: dict


class JobSourceAdapter(Protocol):
    """One instance per configured source (e.g. one per Greenhouse board token).
    `source` must match a `search_adapter` value (spec.md §6.1): currently
    `remotive` or `greenhouse_board`."""

    source: str

    async def fetch_recent(self) -> list[RawPosting]:
        """Fetch + normalize recent postings from this source. Let exceptions
        propagate on transient/persistent HTTP failures — retry/backoff and
        failure isolation are the caller's (app.services.search.run) job, not
        the adapter's."""
        ...
