import pytest
from sqlalchemy import func, select

from app.models import Profile, User
from app.seed import seed_if_needed

pytestmark = pytest.mark.anyio


async def test_seed_creates_exactly_one_user_and_profile_idempotently(db_session):
    await seed_if_needed(db_session)
    await seed_if_needed(db_session)

    user_count = (await db_session.execute(select(func.count()).select_from(User))).scalar_one()
    profile_count = (
        await db_session.execute(select(func.count()).select_from(Profile))
    ).scalar_one()
    assert user_count == 1
    assert profile_count == 1


async def test_get_profile_works_immediately_after_seed(client, seeded, auth_headers):
    response = await client.get("/api/v1/profiles/me", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "dev@localhost"
    assert body["full_name"] == ""


async def test_put_round_trips_links_and_preferences(client, seeded, auth_headers):
    payload = {
        "full_name": "Jamie Rivera",
        "headline": "Senior Backend Engineer",
        "location": "Remote",
        "links": {"github": "https://github.com/jamie", "other": ["https://jamie.dev"]},
        "skills": ["Python", "FastAPI"],
        "preferences": {"remote": "required", "titles": ["backend engineer"]},
    }

    put_response = await client.put(
        "/api/v1/profiles/me", json=payload, headers=auth_headers
    )
    assert put_response.status_code == 200
    body = put_response.json()
    assert body["full_name"] == "Jamie Rivera"
    assert body["links"] == payload["links"]
    assert body["skills"] == payload["skills"]
    assert body["preferences"] == payload["preferences"]

    get_response = await client.get("/api/v1/profiles/me", headers=auth_headers)
    assert get_response.json()["links"] == payload["links"]
    assert get_response.json()["preferences"] == payload["preferences"]


async def test_put_replaces_nested_fields_wholesale(client, seeded, auth_headers):
    await client.put(
        "/api/v1/profiles/me",
        json={"links": {"github": "https://github.com/a"}},
        headers=auth_headers,
    )
    response = await client.put(
        "/api/v1/profiles/me",
        json={"links": {"linkedin": "https://linkedin.com/b"}},
        headers=auth_headers,
    )
    assert response.json()["links"] == {"linkedin": "https://linkedin.com/b"}
