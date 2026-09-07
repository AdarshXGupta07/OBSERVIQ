"""Analytics aggregation, including the 1000-row pagination boundary."""

from app.routers.analytics import _percentile
from app.utils.queries import PAGE_SIZE


def test_overview_of_an_empty_account(client, auth):
    body = client.get("/analytics/overview", headers=auth).json()
    assert body["total_calls"] == 0
    assert body["success_rate"] == 0.0
    assert body["p95_latency_ms"] == 0


def test_overview_totals(client, auth, seed_traces):
    seed_traces(count=8, latency_ms=200, cost_usd=0.002)

    body = client.get("/analytics/overview", headers=auth).json()
    assert body["total_calls"] == 8
    assert body["avg_latency_ms"] == 200
    assert body["total_cost_usd"] == 0.016
    assert body["success_rate"] == 100.0
    assert body["error_count"] == 0


def test_success_rate_and_error_count(client, auth, seed_traces):
    seed_traces(count=3, status="success")
    seed_traces(count=1, status="error", error_message="boom")

    body = client.get("/analytics/overview", headers=auth).json()
    assert body["total_calls"] == 4
    assert body["error_count"] == 1
    assert body["success_rate"] == 75.0


def test_aggregation_reads_past_the_1000_row_cap(client, auth, seed_traces):
    """
    Supabase returns at most 1000 rows per response. Reading a single page
    silently under-reports every metric for any team past that size.
    """
    seed_traces(count=PAGE_SIZE + 250, latency_ms=100, cost_usd=0.001)

    body = client.get("/analytics/overview", headers=auth).json()
    assert body["total_calls"] == PAGE_SIZE + 250
    assert body["total_cost_usd"] == round((PAGE_SIZE + 250) * 0.001, 6)


def test_by_model_groups_and_sorts_by_volume(client, auth, seed_traces):
    seed_traces(count=5, model="gpt-4o-mini")
    seed_traces(count=2, model="claude-3-5-haiku")

    rows = client.get("/analytics/by-model", headers=auth).json()
    assert [r["model"] for r in rows] == ["gpt-4o-mini", "claude-3-5-haiku"]
    assert rows[0]["call_count"] == 5


def test_by_feature_sorts_by_cost(client, auth, seed_traces):
    """The point of this view is finding the expensive feature, not the busy one."""
    seed_traces(count=10, feature_name="cheap-but-busy", cost_usd=0.0001)
    seed_traces(count=2, feature_name="expensive", cost_usd=0.05)

    rows = client.get("/analytics/by-feature", headers=auth).json()
    assert rows[0]["feature_name"] == "expensive"


def test_missing_feature_name_becomes_unknown(client, auth, seed_traces):
    seed_traces(count=3, feature_name=None)
    rows = client.get("/analytics/by-feature", headers=auth).json()
    assert rows[0]["feature_name"] == "unknown"


def test_daily_always_returns_seven_days(client, auth, seed_traces):
    """Zero-traffic days are returned as zeroes so the chart has no gaps."""
    seed_traces(count=2)

    rows = client.get("/analytics/daily", headers=auth).json()
    assert len(rows) == 7
    assert all("label" in r and "call_count" in r for r in rows)
    assert rows[-1]["call_count"] == 2  # today


def test_analytics_only_covers_the_calling_team(client, auth, db, seed_traces):
    from tests.conftest import FakeTable

    seed_traces(count=3)
    db.tables.setdefault("traces", FakeTable()).insert({
        "team_id": "some-other-team", "model": "gpt-4o", "latency_ms": 9999,
        "cost_usd": 99.0, "status": "success", "created_at": "2026-01-01T00:00:00+00:00",
    })

    body = client.get("/analytics/overview", headers=auth).json()
    assert body["total_calls"] == 3
    assert body["total_cost_usd"] < 1.0


# ── percentiles ──

def test_percentile_of_a_known_distribution():
    values = sorted(range(1, 101))  # 1..100
    assert _percentile(values, 50) == 50
    assert _percentile(values, 95) == 95
    assert _percentile(values, 99) == 99


def test_percentile_edge_cases():
    assert _percentile([], 95) == 0
    assert _percentile([42], 95) == 42


def test_percentiles_expose_a_tail_the_average_hides(client, auth, seed_traces):
    """99 fast calls and one 10s call: the mean looks fine, p99 does not."""
    seed_traces(count=99, latency_ms=100)
    seed_traces(count=1, latency_ms=10_000)

    body = client.get("/analytics/overview", headers=auth).json()
    assert body["p50_latency_ms"] == 100
    assert body["avg_latency_ms"] < 250
    assert body["p99_latency_ms"] >= 100
    assert body["p99_latency_ms"] <= 10_000
