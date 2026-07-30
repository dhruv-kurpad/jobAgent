import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.services.search.adapters.remotive import RemotiveAdapter

pytestmark = pytest.mark.anyio

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "remotive"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text())


def _transport_for(
    payload: dict | None, status_code: int = 200, body: bytes | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if body is not None:
            return httpx.Response(status_code, content=body)
        return httpx.Response(status_code, json=payload)

    return httpx.MockTransport(handler)


async def test_fetch_recent_normalizes_fresh_postings():
    transport = _transport_for(_load_fixture("fresh.json"))
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RemotiveAdapter(client=client)
        postings = await adapter.fetch_recent()

    assert len(postings) == 2

    first = postings[0]
    assert first["external_id"] == "100001"
    assert first["source"] == "remotive"
    assert first["title"] == "Senior Backend Engineer"
    assert first["company"] == "Acme Corp"
    assert first["location"] == "USA Only"
    assert first["is_remote"] is True
    assert first["url"] == (
        "https://remotive.com/remote-jobs/software-dev/senior-backend-engineer-100001"
    )
    assert "Build and scale" in first["description"]
    assert first["raw"]["id"] == 100001

    assert first["posted_at"] is not None
    assert first["posted_at"].tzinfo is not None
    assert first["posted_at"] == datetime(2026, 7, 28, 10, 0, 0, tzinfo=UTC)

    second = postings[1]
    assert second["external_id"] == "100002"
    assert second["company"] == "Widgets Inc"
    assert second["is_remote"] is True


async def test_fetch_recent_skips_malformed_entry():
    transport = _transport_for(_load_fixture("malformed.json"))
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RemotiveAdapter(client=client)
        postings = await adapter.fetch_recent()

    assert len(postings) == 1
    assert postings[0]["external_id"] == "100005"
    assert postings[0]["company"] == "Widgets Inc"


async def test_fetch_recent_raises_on_non_200_response():
    transport = _transport_for(None, status_code=503, body=b"service unavailable")
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RemotiveAdapter(client=client)
        with pytest.raises(httpx.HTTPStatusError):
            await adapter.fetch_recent()


async def test_fetch_recent_raises_on_non_json_body():
    transport = _transport_for(None, status_code=200, body=b"not json at all")
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RemotiveAdapter(client=client)
        with pytest.raises(Exception):
            await adapter.fetch_recent()


async def test_fetch_recent_raises_when_jobs_key_missing():
    transport = _transport_for({"not_jobs": []})
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = RemotiveAdapter(client=client)
        with pytest.raises(KeyError):
            await adapter.fetch_recent()
