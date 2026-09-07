"""
Aggregate views over a team's traces.

Aggregation happens in Python rather than SQL because Supabase's REST API
offers limited grouping. Rows are read through `fetch_all`, which pages
past the 1000-row response cap — a single .select() would silently
under-report every metric for any team past that size.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from app.utils.auth import get_current_team
from app.utils.queries import fetch_all

router = APIRouter(prefix="/analytics", tags=["Analytics"])


def _percentile(sorted_values: list, pct: float) -> int:
    """
    Nearest-rank percentile. `sorted_values` must already be sorted.

    Averages hide the tail: a p99 of 8s next to a 400ms mean is the
    difference between "fine" and "1% of users are timing out".
    """
    if not sorted_values:
        return 0

    rank = max(1, int(round(pct / 100 * len(sorted_values))))
    return int(sorted_values[min(rank, len(sorted_values)) - 1])


def _summarize(traces: list) -> dict:
    """Shared roll-up for a bucket of traces."""
    calls = len(traces)
    if not calls:
        return {
            "call_count": 0,
            "avg_latency_ms": 0,
            "total_cost_usd": 0.0,
            "success_rate": 0.0,
        }

    latencies = [t["latency_ms"] or 0 for t in traces]
    successes = sum(1 for t in traces if t["status"] == "success")

    return {
        "call_count": calls,
        "avg_latency_ms": round(sum(latencies) / calls),
        "total_cost_usd": round(sum(float(t["cost_usd"] or 0) for t in traces), 6),
        "success_rate": round((successes / calls) * 100, 1),
    }


@router.get("/overview")
async def get_overview(team: dict = Depends(get_current_team)):
    """Headline stats for the dashboard, including latency percentiles."""
    traces = fetch_all("traces", "latency_ms, cost_usd, status", team["id"])

    if not traces:
        return {
            "total_calls": 0,
            "avg_latency_ms": 0,
            "p50_latency_ms": 0,
            "p95_latency_ms": 0,
            "p99_latency_ms": 0,
            "total_cost_usd": 0.0,
            "success_rate": 0.0,
            "error_count": 0,
        }

    total = len(traces)
    latencies = sorted(t["latency_ms"] or 0 for t in traces)
    successes = sum(1 for t in traces if t["status"] == "success")

    return {
        "total_calls": total,
        "avg_latency_ms": round(sum(latencies) / total),
        "p50_latency_ms": _percentile(latencies, 50),
        "p95_latency_ms": _percentile(latencies, 95),
        "p99_latency_ms": _percentile(latencies, 99),
        "total_cost_usd": round(sum(float(t["cost_usd"] or 0) for t in traces), 6),
        "success_rate": round((successes / total) * 100, 1),
        "error_count": total - successes,
    }


@router.get("/by-model")
async def get_by_model(team: dict = Depends(get_current_team)):
    """Per-model breakdown, most-used first."""
    traces = fetch_all("traces", "model, latency_ms, cost_usd, status", team["id"])

    buckets = defaultdict(list)
    for t in traces:
        buckets[t["model"] or "unknown"].append(t)

    rows = [{"model": model, **_summarize(group)} for model, group in buckets.items()]
    return sorted(rows, key=lambda r: r["call_count"], reverse=True)


@router.get("/by-feature")
async def get_by_feature(team: dict = Depends(get_current_team)):
    """
    Per-feature breakdown, most expensive first.

    This is the view that answers "which feature is burning the budget",
    so it sorts by cost rather than call count.
    """
    traces = fetch_all("traces", "feature_name, latency_ms, cost_usd, status", team["id"])

    buckets = defaultdict(list)
    for t in traces:
        buckets[t["feature_name"] or "unknown"].append(t)

    rows = [
        {"feature_name": feature, **_summarize(group)}
        for feature, group in buckets.items()
    ]
    return sorted(rows, key=lambda r: r["total_cost_usd"], reverse=True)


@router.get("/daily")
async def get_daily(team: dict = Depends(get_current_team)):
    """
    Last 7 days of usage.

    Days with no traffic are returned as zero rows rather than omitted,
    so the chart shows a continuous line instead of collapsing gaps.
    """
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=7)).isoformat()

    traces = fetch_all(
        "traces",
        "created_at, cost_usd, latency_ms, status",
        team["id"],
        since=since,
    )

    by_date = defaultdict(list)
    for t in traces:
        by_date[t["created_at"][:10]].append(t)

    rows = []
    for days_ago in range(6, -1, -1):
        day = now - timedelta(days=days_ago)
        key = day.strftime("%Y-%m-%d")
        group = by_date.get(key, [])
        summary = _summarize(group)

        rows.append({
            "date": key,
            "label": day.strftime("%b %d"),
            "call_count": summary["call_count"],
            "total_cost_usd": summary["total_cost_usd"],
            "avg_latency_ms": summary["avg_latency_ms"],
            "error_count": sum(1 for t in group if t["status"] != "success"),
        })

    return rows
