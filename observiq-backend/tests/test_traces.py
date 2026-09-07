"""Trace ingestion and pagination."""


def valid_trace(**overrides):
    payload = {
        "model": "llama-3.3-70b-versatile",
        "input": "why is the sky blue",
        "output": "rayleigh scattering",
        "prompt_tokens": 12,
        "completion_tokens": 8,
        "latency_ms": 342,
        "cost_usd": 0.000013,
        "status": "success",
        "feature_name": "chat",
        "user_identifier": "user_9",
    }
    payload.update(overrides)
    return payload


def test_create_trace(client, auth):
    response = client.post("/traces", json=valid_trace(), headers=auth)
    assert response.status_code == 201

    body = response.json()
    assert body["model"] == "llama-3.3-70b-versatile"
    assert body["latency_ms"] == 342
    assert body["id"]


def test_model_is_required(client, auth):
    response = client.post("/traces", json={"input": "no model"}, headers=auth)
    assert response.status_code == 422


def test_optional_fields_default_sensibly(client, auth):
    """A trace with only a model is still worth recording."""
    body = client.post("/traces", json={"model": "gpt-4o"}, headers=auth).json()
    assert body["prompt_tokens"] == 0
    assert body["cost_usd"] == 0.0
    assert body["status"] == "success"
    assert body["input"] is None


def test_team_id_cannot_be_forged(client, auth, team):
    """team_id comes from the API key, never from the request body."""
    body = client.post(
        "/traces",
        json=valid_trace(team_id="victim-team-id"),
        headers=auth,
    ).json()
    assert body["team_id"] == team["id"]


def test_error_traces_are_recorded(client, auth):
    body = client.post(
        "/traces",
        json=valid_trace(status="error", error_message="rate limited", output=None),
        headers=auth,
    ).json()
    assert body["status"] == "error"
    assert body["error_message"] == "rate limited"


def test_pagination(client, auth, seed_traces):
    seed_traces(count=25)

    first = client.get("/traces?page=1&limit=10", headers=auth).json()
    assert len(first["traces"]) == 10
    assert first["total"] == 25

    third = client.get("/traces?page=3&limit=10", headers=auth).json()
    assert len(third["traces"]) == 5

    ids = {t["id"] for t in first["traces"]}
    assert not ids & {t["id"] for t in third["traces"]}


def test_traces_are_newest_first(client, auth, seed_traces):
    seed_traces(count=5)
    traces = client.get("/traces", headers=auth).json()["traces"]
    timestamps = [t["created_at"] for t in traces]
    assert timestamps == sorted(timestamps, reverse=True)


def test_limit_is_capped(client, auth):
    """Without a ceiling, one request could pull the whole table."""
    assert client.get("/traces?limit=10000", headers=auth).status_code == 422
    assert client.get("/traces?limit=0", headers=auth).status_code == 422
    assert client.get("/traces?page=0", headers=auth).status_code == 422
    assert client.get("/traces?limit=100", headers=auth).status_code == 200


def test_unknown_trace_id_returns_404(client, auth):
    response = client.get("/traces/00000000-0000-0000-0000-000000000000", headers=auth)
    assert response.status_code == 404
