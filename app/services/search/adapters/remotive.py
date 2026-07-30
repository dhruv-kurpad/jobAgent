from datetime import UTC, datetime

import httpx

from app.services.search.adapters.base import RawPosting

DEFAULT_BASE_URL = "https://remotive.com/api/remote-jobs"

_REQUIRED_FIELDS = ("id", "url", "title", "company_name")


class RemotiveAdapter:
    """Adapter for the Remotive public remote-jobs API. Remotive is a
    remote-only job board, so every posting is normalized with
    `is_remote=True` — that's a property of the source, not something to
    infer from location text.
    """

    source = "remotive"

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url
        self._client = client

    async def fetch_recent(self) -> list[RawPosting]:
        if self._client is not None:
            response = await self._client.get(self._base_url)
            payload = self._parse_response(response)
        else:
            async with httpx.AsyncClient() as client:
                response = await client.get(self._base_url)
                payload = self._parse_response(response)

        jobs = payload["jobs"]
        if not isinstance(jobs, list):
            raise ValueError("Remotive response 'jobs' field is not a list")

        postings: list[RawPosting] = []
        for job in jobs:
            posting = self._normalize(job)
            if posting is not None:
                postings.append(posting)
        return postings

    @staticmethod
    def _parse_response(response: httpx.Response) -> dict:
        response.raise_for_status()
        payload = response.json()
        if "jobs" not in payload:
            raise KeyError("Remotive response missing 'jobs' key")
        return payload

    @staticmethod
    def _normalize(job: dict) -> RawPosting | None:
        if any(job.get(field) in (None, "") for field in _REQUIRED_FIELDS):
            return None

        return RawPosting(
            external_id=str(job["id"]),
            source="remotive",
            title=job["title"],
            company=job["company_name"],
            location=job.get("candidate_required_location"),
            is_remote=True,
            url=job["url"],
            description=job.get("description", ""),
            posted_at=_parse_posted_at(job.get("publication_date")),
            raw=job,
        )


def _parse_posted_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    else:
        parsed = parsed.astimezone(UTC)
    return parsed
