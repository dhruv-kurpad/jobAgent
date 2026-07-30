import json
from pathlib import Path

import httpx
import pytest

from app.services.search.adapters.greenhouse import GreenhouseBoardAdapter

pytestmark = pytest.mark.anyio

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "greenhouse"


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text())


def _client_for(payload, status_code: int = 200) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(payload, Exception):
            raise payload
        if isinstance(payload, (bytes, str)):
            return httpx.Response(status_code, content=payload)
        return httpx.Response(status_code, json=payload)

    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport)


async def test_fresh_returns_normalized_postings():
    fixture = _load_fixture("fresh.json")
    client = _client_for(fixture)
    adapter = GreenhouseBoardAdapter(token="acme", company="Acme Corp", client=client)

    postings = await adapter.fetch_recent()

    assert len(postings) == 2

    first = postings[0]
    assert first["external_id"] == "4020001"
    assert first["source"] == "greenhouse_board"
    assert first["title"] == "Staff Software Engineer"
    assert first["company"] == "Acme Corp"
    assert first["location"] == "Remote - US"
    assert first["is_remote"] is True
    assert first["url"] == "https://boards.greenhouse.io/acme/jobs/4020001"
    assert first["description"] == "<p>Build and scale our core platform.</p>"
    assert first["posted_at"] is None
    assert first["raw"] == fixture["jobs"][0]

    second = postings[1]
    assert second["external_id"] == "4020002"
    assert second["location"] == "San Francisco, CA"
    assert second["is_remote"] is False
    assert second["posted_at"] is None


async def test_malformed_entry_is_skipped():
    fixture = _load_fixture("malformed.json")
    client = _client_for(fixture)
    adapter = GreenhouseBoardAdapter(token="acme", client=client)

    postings = await adapter.fetch_recent()

    assert len(postings) == 1
    assert postings[0]["external_id"] == "4020005"
    assert postings[0]["title"] == "Support Engineer"


async def test_company_defaults_to_token_when_not_provided():
    fixture = _load_fixture("fresh.json")
    client = _client_for(fixture)
    adapter = GreenhouseBoardAdapter(token="acme")

    postings = await GreenhouseBoardAdapter(
        token="acme", client=client
    ).fetch_recent()

    assert adapter.company == "acme"
    assert all(p["company"] == "acme" for p in postings)


async def test_non_200_response_raises():
    client = _client_for({"error": "not found"}, status_code=404)
    adapter = GreenhouseBoardAdapter(token="doesnotexist", client=client)

    with pytest.raises(httpx.HTTPStatusError):
        await adapter.fetch_recent()


async def test_non_json_body_raises():
    client = _client_for("not json at all", status_code=200)
    adapter = GreenhouseBoardAdapter(token="acme", client=client)

    with pytest.raises(Exception):
        await adapter.fetch_recent()


async def test_missing_jobs_key_raises():
    client = _client_for({"meta": {"total": 0}}, status_code=200)
    adapter = GreenhouseBoardAdapter(token="acme", client=client)

    with pytest.raises(KeyError):
        await adapter.fetch_recent()
