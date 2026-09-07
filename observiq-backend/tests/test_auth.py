"""Authentication and tenant isolation — the parts where a bug leaks customer data."""

import uuid

PROTECTED = [
    ("GET", "/teams/me"),
    ("GET", "/traces"),
    ("POST", "/traces"),
    ("GET", "/analytics/overview"),
    ("GET", "/analytics/by-model"),
    ("GET", "/analytics/by-feature"),
    ("GET", "/analytics/daily"),
    ("GET", "/anomalies"),
]


def test_every_protected_route_rejects_a_missing_key(client):
    for method, path in PROTECTED:
        response = client.request(method, path, json={})
        assert response.status_code == 401, f"{method} {path} returned {response.status_code}"


def test_malformed_authorization_header_is_rejected(client):
    for header in ["", "not-bearer", "Bearer", "Basic abc123", "Bearer wrong_prefix"]:
        response = client.get("/traces", headers={"Authorization": header})
        assert response.status_code == 401


def test_unknown_but_well_formed_key_is_rejected(client):
    response = client.get("/traces", headers={"Authorization": f"Bearer oiq_{'a' * 64}"})
    assert response.status_code == 401


def test_valid_key_is_accepted(client, auth, team):
    response = client.get("/teams/me", headers=auth)
    assert response.status_code == 200
    assert response.json()["id"] == team["id"]


def test_raw_api_key_is_never_stored(db, team):
    """Only the hash is persisted, so a database dump can't be replayed."""
    stored = db.tables["teams"].rows[0]
    assert team["api_key"] not in str(stored)
    assert stored["api_key_hash"] != team["api_key"]
    assert len(stored["api_key_hash"]) == 64


def test_key_is_not_returned_again_after_registration(client, auth):
    body = client.get("/teams/me", headers=auth).json()
    assert "api_key" not in body
    assert "api_key_hash" not in body
    assert body["api_key_prefix"].startswith("oiq_")


def test_a_team_cannot_read_another_teams_traces(client, db, auth, team):
    """The isolation guarantee: knowing a trace ID is not enough."""
    from tests.conftest import FakeTable

    other = client.post(
        "/teams/register",
        json={"name": "Other", "email": f"{uuid.uuid4().hex[:8]}@example.com"},
    ).json()

    table = db.tables.setdefault("traces", FakeTable())
    victim = table.insert({
        "team_id": other["id"],
        "model": "gpt-4o",
        "input": "other team's private prompt",
        "output": "secret",
        "prompt_tokens": 1, "completion_tokens": 1, "latency_ms": 1,
        "cost_usd": 0.0, "status": "success", "error_message": None,
        "feature_name": None, "user_identifier": None,
    })

    response = client.get(f"/traces/{victim['id']}", headers=auth)
    assert response.status_code == 404

    listed = client.get("/traces", headers=auth).json()["traces"]
    assert all(t["id"] != victim["id"] for t in listed)


def test_duplicate_email_is_rejected(client):
    email = f"{uuid.uuid4().hex[:8]}@example.com"
    assert client.post("/teams/register", json={"name": "A", "email": email}).status_code == 200

    duplicate = client.post("/teams/register", json={"name": "B", "email": email})
    assert duplicate.status_code == 400


def test_invalid_email_is_rejected(client):
    response = client.post("/teams/register", json={"name": "A", "email": "not-an-email"})
    assert response.status_code == 422


def test_generated_keys_are_unique_and_well_formed(client):
    keys = set()
    for _ in range(5):
        body = client.post(
            "/teams/register",
            json={"name": "T", "email": f"{uuid.uuid4().hex[:8]}@example.com"},
        ).json()
        assert body["api_key"].startswith("oiq_")
        assert len(body["api_key"]) == 68  # "oiq_" + 64 hex chars
        keys.add(body["api_key"])

    assert len(keys) == 5
