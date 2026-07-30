from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.models import Job

pytestmark = pytest.mark.anyio


def _make_job(**overrides) -> Job:
    defaults = dict(
        external_id="ext-1",
        source="remotive",
        title="Backend Engineer",
        company="Acme Corp",
        location="Remote",
        is_remote=True,
        url="https://example.com/jobs/1",
        description="Build things.",
        posted_at=datetime(2026, 7, 28, tzinfo=UTC),
        discovered_at=datetime(2026, 7, 29, tzinfo=UTC),
        fingerprint=str(uuid4()),
        raw={"id": "ext-1"},
        match_score=0.8,
    )
    defaults.update(overrides)
    return Job(**defaults)


async def test_list_jobs_returns_freshness_lag_hours(db_session, client, auth_headers):
    db_session.add(_make_job())
    await db_session.commit()

    response = await client.get("/api/v1/jobs", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["freshness_lag_hours"] == pytest.approx(24.0)


async def test_list_jobs_filters_by_source_and_q(db_session, client, auth_headers):
    db_session.add_all(
        [
            _make_job(source="remotive", title="Backend Engineer", fingerprint=str(uuid4())),
            _make_job(
                source="greenhouse_board", title="Frontend Engineer", fingerprint=str(uuid4())
            ),
        ]
    )
    await db_session.commit()

    by_source = await client.get(
        "/api/v1/jobs", params={"source": "greenhouse_board"}, headers=auth_headers
    )
    assert by_source.status_code == 200
    assert [j["title"] for j in by_source.json()["items"]] == ["Frontend Engineer"]

    by_q = await client.get("/api/v1/jobs", params={"q": "backend"}, headers=auth_headers)
    assert by_q.status_code == 200
    assert [j["title"] for j in by_q.json()["items"]] == ["Backend Engineer"]


async def test_list_jobs_filters_by_since(db_session, client, auth_headers):
    db_session.add_all(
        [
            _make_job(
                external_id="old",
                fingerprint=str(uuid4()),
                discovered_at=datetime(2026, 7, 1, tzinfo=UTC),
            ),
            _make_job(
                external_id="new",
                fingerprint=str(uuid4()),
                discovered_at=datetime(2026, 7, 29, tzinfo=UTC),
            ),
        ]
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/jobs", params={"since": "2026-07-15T00:00:00Z"}, headers=auth_headers
    )

    assert response.status_code == 200
    assert [j["external_id"] for j in response.json()["items"]] == ["new"]


async def test_list_jobs_pagination_cursor(db_session, client, auth_headers):
    base = datetime(2026, 7, 29, tzinfo=UTC)
    db_session.add_all(
        [
            _make_job(
                fingerprint=str(uuid4()),
                discovered_at=base - timedelta(hours=i),
                external_id=str(i),
            )
            for i in range(3)
        ]
    )
    await db_session.commit()

    first_page = await client.get("/api/v1/jobs", params={"limit": 2}, headers=auth_headers)
    assert first_page.status_code == 200
    first_body = first_page.json()
    assert len(first_body["items"]) == 2
    assert first_body["next_cursor"] is not None

    second_page = await client.get(
        "/api/v1/jobs",
        params={"limit": 2, "cursor": first_body["next_cursor"]},
        headers=auth_headers,
    )
    assert second_page.status_code == 200
    second_body = second_page.json()
    assert len(second_body["items"]) == 1
    assert second_body["next_cursor"] is None

    all_ids = {item["id"] for item in first_body["items"] + second_body["items"]}
    assert len(all_ids) == 3


async def test_get_job_returns_raw_and_404_for_missing(db_session, client, auth_headers):
    job = _make_job()
    db_session.add(job)
    await db_session.commit()

    found = await client.get(f"/api/v1/jobs/{job.id}", headers=auth_headers)
    assert found.status_code == 200
    assert found.json()["raw"] == {"id": "ext-1"}

    missing = await client.get(f"/api/v1/jobs/{uuid4()}", headers=auth_headers)
    assert missing.status_code == 404


async def test_search_run_returns_202_with_run_id(client, auth_headers, monkeypatch):
    import app.routers.jobs as jobs_module

    # Avoid any real adapter/network call from the background task — this
    # endpoint's contract (202 + run_id/status) is what's under test here;
    # run_search's own behavior is covered directly in test_search_run.py.
    monkeypatch.setattr(jobs_module, "build_adapters", lambda names=None: [])

    response = await client.post("/api/v1/search/run", headers=auth_headers)

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "started"
    assert "run_id" in body
