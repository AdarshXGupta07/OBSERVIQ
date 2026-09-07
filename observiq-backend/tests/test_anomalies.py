"""
Anomaly detection.

The LLM call itself is stubbed — these tests cover the parts that have to
be right regardless of what the model says: parsing its output, refusing
to trust it, and not falling over when it misbehaves.
"""

import pytest

from app.routers import anomalies as mod
from app.routers.anomalies import extract_json_array, normalize_anomaly


# ── parsing model output ──

def test_plain_json_array():
    parsed = extract_json_array('[{"severity": "high", "title": "t", "description": "d"}]')
    assert len(parsed) == 1
    assert parsed[0]["severity"] == "high"


def test_markdown_fenced_json():
    raw = '```json\n[{"severity": "low", "title": "t", "description": "d"}]\n```'
    assert len(extract_json_array(raw)) == 1


def test_unlabelled_fence():
    assert len(extract_json_array('```\n[{"title": "t", "description": "d"}]\n```')) == 1


def test_json_with_prose_around_it():
    """Models ignore 'respond only with JSON' more often than you'd like."""
    raw = 'Here is what I found:\n[{"title": "t", "description": "d"}]\nHope that helps!'
    assert len(extract_json_array(raw)) == 1


def test_empty_array():
    assert extract_json_array("[]") == []


def test_unparseable_output_returns_empty_rather_than_raising():
    for raw in ["", "   ", "not json at all", "[{broken", "{}", "null", "```json\n```"]:
        assert extract_json_array(raw) == []


def test_a_single_stray_backtick_fence_does_not_crash():
    """The old implementation did `raw.split('```')[1]` and raised IndexError."""
    assert extract_json_array("```") == []

    # An unclosed fence still yields the array via bracket matching; the
    # empty object it contains is then dropped by normalize_anomaly.
    recovered = extract_json_array("``` [{}] ")
    assert recovered == [{}]
    assert normalize_anomaly(recovered[0]) is None


# ── validating model output ──

def test_valid_anomaly_passes_through():
    result = normalize_anomaly({
        "severity": "high",
        "title": "Latency spike",
        "description": "p99 tripled",
        "affected_trace_ids": ["a", "b"],
    })
    assert result["severity"] == "high"
    assert result["affected_trace_ids"] == ["a", "b"]


def test_invented_severity_falls_back_to_medium():
    """The DB has a CHECK constraint; an unchecked value would fail the insert."""
    for bogus in ["critical", "CATASTROPHIC", "", None, 5]:
        assert normalize_anomaly({
            "severity": bogus, "title": "t", "description": "d",
        })["severity"] == "medium"


def test_rows_missing_required_fields_are_dropped():
    assert normalize_anomaly({"severity": "high"}) is None
    assert normalize_anomaly({"title": "t"}) is None
    assert normalize_anomaly({"title": "", "description": "d"}) is None
    assert normalize_anomaly("not a dict") is None


def test_long_text_is_truncated_to_column_widths():
    result = normalize_anomaly({
        "severity": "low",
        "title": "x" * 500,
        "description": "y" * 900,
    })
    assert len(result["title"]) == 60
    assert len(result["description"]) == 200


def test_malformed_trace_ids_become_an_empty_list():
    assert normalize_anomaly({
        "title": "t", "description": "d", "affected_trace_ids": "not-a-list",
    })["affected_trace_ids"] == []


# ── endpoints ──

def test_listing_anomalies_requires_auth(client):
    assert client.get("/anomalies").status_code == 401


def test_listing_is_empty_for_a_new_team(client, auth):
    body = client.get("/anomalies", headers=auth).json()
    assert body == {"anomalies": [], "total": 0}


def test_analyze_returns_503_when_groq_is_not_configured(client, auth, monkeypatch):
    """The rest of the API must work without a Groq key."""
    mod.get_groq_client.cache_clear()
    monkeypatch.setattr(mod.settings, "groq_api_key", "")

    response = client.post("/anomalies/analyze", headers=auth)
    assert response.status_code == 503
    mod.get_groq_client.cache_clear()


def test_resolving_an_unknown_anomaly_returns_404(client, auth):
    response = client.patch(
        "/anomalies/00000000-0000-0000-0000-000000000000/resolve",
        headers=auth,
    )
    assert response.status_code == 404


# ── the detection pipeline, with a stubbed model ──

class StubGroq:
    """Returns a canned completion in the OpenAI response shape."""

    def __init__(self, content):
        self._content = content
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message})()
        response = type("R", (), {"choices": [choice]})()
        self.chat = type("Chat", (), {
            "completions": type("Comp", (), {
                "create": staticmethod(lambda **kw: response)
            })()
        })()


@pytest.fixture
def stub_groq(monkeypatch):
    """
    Replace the Groq client factory with one returning a canned response.

    monkeypatch swaps in a plain lambda, so the lru_cache is cleared here
    (before the patch) and again on teardown once the real function is
    restored — never on the lambda, which has no cache to clear.
    """
    mod.get_groq_client.cache_clear()

    def _install(content):
        monkeypatch.setattr(mod, "get_groq_client", lambda: StubGroq(content))

    yield _install

    monkeypatch.undo()
    mod.get_groq_client.cache_clear()


def test_detection_stores_what_the_model_finds(db, team, seed_traces, stub_groq):
    seed_traces(count=10, latency_ms=8000)
    stub_groq('[{"severity": "high", "title": "Latency spike", '
              '"description": "p99 above 8s", "affected_trace_ids": []}]')

    assert mod.run_anomaly_detection(team["id"]) == 1

    stored = db.tables["anomalies"].rows
    assert stored[0]["title"] == "Latency spike"
    assert stored[0]["team_id"] == team["id"]
    assert stored[0]["resolved"] is False


def test_detection_skips_teams_with_too_little_data(db, team, seed_traces, stub_groq):
    seed_traces(count=2)
    stub_groq('[{"severity": "high", "title": "t", "description": "d"}]')

    assert mod.run_anomaly_detection(team["id"]) == 0
    assert "anomalies" not in db.tables


def test_garbage_model_output_stores_nothing_and_does_not_raise(db, team, seed_traces, stub_groq):
    seed_traces(count=10)
    stub_groq("I'm sorry, I can't help with that.")

    assert mod.run_anomaly_detection(team["id"]) == 0


def test_partially_valid_output_stores_only_the_good_rows(db, team, seed_traces, stub_groq):
    seed_traces(count=10)
    stub_groq('['
              '{"severity": "high", "title": "real", "description": "d"},'
              '{"severity": "high"},'
              '{"title": "also real", "description": "d", "severity": "nonsense"}'
              ']')

    assert mod.run_anomaly_detection(team["id"]) == 2
    stored = db.tables["anomalies"].rows
    assert {r["title"] for r in stored} == {"real", "also real"}
    assert all(r["severity"] in {"low", "medium", "high"} for r in stored)
