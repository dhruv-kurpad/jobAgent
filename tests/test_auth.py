import pytest

pytestmark = pytest.mark.anyio


async def test_health_does_not_require_auth(client):
    response = await client.get("/health")
    assert response.status_code == 200


async def test_profiles_me_requires_auth(client):
    response = await client.get("/api/v1/profiles/me")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


async def test_profiles_me_rejects_invalid_key(client):
    response = await client.get(
        "/api/v1/profiles/me", headers={"Authorization": "Bearer wrong-key"}
    )
    assert response.status_code == 401


async def test_profiles_me_accepts_valid_key(client, seeded, auth_headers):
    response = await client.get("/api/v1/profiles/me", headers=auth_headers)
    assert response.status_code == 200
