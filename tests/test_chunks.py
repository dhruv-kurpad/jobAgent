from pathlib import Path

import pytest

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"


async def test_list_chunks_excludes_embeddings(client, seeded, auth_headers):
    text = (FIXTURES / "resume.md").read_text()
    await client.post("/api/v1/profiles/me/resume", data={"text": text}, headers=auth_headers)

    response = await client.get("/api/v1/profiles/me/chunks", headers=auth_headers)
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) > 0
    assert all("embedding" not in item for item in items)


async def test_list_chunks_filters_by_section(client, seeded, auth_headers):
    text = (FIXTURES / "resume.md").read_text()
    await client.post("/api/v1/profiles/me/resume", data={"text": text}, headers=auth_headers)

    response = await client.get(
        "/api/v1/profiles/me/chunks", params={"section": "experience"}, headers=auth_headers
    )
    items = response.json()["items"]
    assert len(items) == 2
    assert all(item["section"] == "experience" for item in items)
