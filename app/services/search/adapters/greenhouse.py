import httpx

from app.services.search.adapters.base import RawPosting

BOARD_API_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"


class GreenhouseBoardAdapter:
    """Adapter for a single Greenhouse Job Board (one instance per configured
    board token, per GREENHOUSE_BOARD_TOKENS — see base.JobSourceAdapter)."""

    source = "greenhouse_board"

    def __init__(
        self,
        token: str,
        company: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.token = token
        # Known limitation: the public Greenhouse board API does not return a
        # company display name in the job payload, and this system has no
        # token->company-name mapping yet. Best-effort placeholder: fall back
        # to the raw token until that mapping exists.
        self.company = company if company is not None else token
        self._client = client

    async def fetch_recent(self) -> list[RawPosting]:
        url = BOARD_API_URL.format(token=self.token)
        params = {"content": "true"}

        if self._client is not None:
            response = await self._client.get(url, params=params)
        else:
            async with httpx.AsyncClient() as client:
                response = await client.get(url, params=params)

        response.raise_for_status()
        payload = response.json()

        jobs = payload["jobs"]
        if not isinstance(jobs, list):
            raise ValueError("Greenhouse board response 'jobs' field is not a list")

        postings: list[RawPosting] = []
        for job in jobs:
            try:
                external_id = str(job["id"])
                title = job["title"]
                url_ = job["absolute_url"]
            except KeyError:
                # Skip this single malformed entry rather than aborting the
                # whole fetch — one bad job in a board shouldn't take down
                # every other posting from that board.
                continue

            location_name = (job.get("location") or {}).get("name")
            is_remote = bool(location_name and "remote" in location_name.lower())

            postings.append(
                RawPosting(
                    external_id=external_id,
                    source=self.source,
                    title=title,
                    company=self.company,
                    location=location_name,
                    is_remote=is_remote,
                    url=url_,
                    description=job.get("content", ""),
                    # The public board API only exposes `updated_at` (last
                    # edit time), not an original posting timestamp. Using it
                    # as `posted_at` would misrepresent when the job was first
                    # posted, so we deliberately leave this unset.
                    posted_at=None,
                    raw=job,
                )
            )

        return postings
