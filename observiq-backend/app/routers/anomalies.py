"""
Anomaly detection.

Threshold rules catch what you already knew to look for. This sends a
window of recent traces to an LLM and asks what looks wrong, which
surfaces patterns nobody wrote a rule for — a model that got slower after
a version bump, one feature quietly generating most of the errors.
"""

import json
import logging
import re
from functools import lru_cache

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.config import settings
from app.database import supabase
from app.utils.auth import get_current_team

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/anomalies", tags=["Anomalies"])

# Traces are analyzed in windows of this size — enough context for the
# model to spot a trend, small enough to stay inside the prompt budget.
ANALYSIS_WINDOW = 50
MIN_TRACES_TO_ANALYZE = 3

VALID_SEVERITIES = {"low", "medium", "high"}


@lru_cache(maxsize=1)
def get_groq_client():
    """
    Built on first use, not at import.

    Constructing it at module scope makes the whole API fail to start
    when GROQ_API_KEY is unset, even though every other endpoint works
    fine without it.
    """
    if not settings.groq_api_key:
        return None

    from groq import Groq
    return Groq(api_key=settings.groq_api_key)


@router.get("")
async def get_anomalies(
    resolved: bool = False,
    limit: int = Query(20, ge=1, le=100),
    team: dict = Depends(get_current_team),
):
    """List this team's anomalies. Unresolved only, unless asked otherwise."""
    result = (
        supabase.table("anomalies")
        .select("*")
        .eq("team_id", team["id"])
        .eq("resolved", resolved)
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )

    return {"anomalies": result.data, "total": len(result.data)}


@router.post("/analyze")
async def analyze_traces(
    background_tasks: BackgroundTasks,
    team: dict = Depends(get_current_team),
):
    """
    Kick off detection over recent traces.

    Returns immediately; the LLM call takes seconds and the client polls
    GET /anomalies for the result.
    """
    if get_groq_client() is None:
        raise HTTPException(
            status_code=503,
            detail="Anomaly detection is not configured — GROQ_API_KEY is unset.",
        )

    background_tasks.add_task(run_anomaly_detection, team["id"])
    return {"message": "Analysis started", "status": "processing"}


@router.patch("/{anomaly_id}/resolve")
async def resolve_anomaly(
    anomaly_id: str,
    team: dict = Depends(get_current_team),
):
    """Mark an anomaly resolved. Scoped to the team so IDs can't be guessed across tenants."""
    result = (
        supabase.table("anomalies")
        .update({"resolved": True})
        .eq("id", anomaly_id)
        .eq("team_id", team["id"])
        .execute()
    )

    if not result.data:
        raise HTTPException(status_code=404, detail="Anomaly not found")

    return {"message": "Anomaly resolved", "id": anomaly_id}


PROMPT_TEMPLATE = """You are an AI monitoring expert. Analyze these AI application traces and detect anomalies.

Traces data:
{traces}

Detect anomalies like:
- High latency spikes (>2000ms)
- High error rates (>20% errors)
- Unusual cost spikes
- Repeated errors with the same message
- Performance degradation over time

Respond ONLY with a JSON array. No explanation, no markdown, just raw JSON:
[
  {{
    "severity": "high",
    "title": "Short title (max 60 chars)",
    "description": "Clear description of the anomaly (max 200 chars)",
    "affected_trace_ids": ["uuid1", "uuid2"]
  }}
]

If no anomalies are found, respond with an empty array: []"""


def extract_json_array(raw: str) -> list:
    """
    Pull a JSON array out of an LLM response.

    Models wrap JSON in ```json fences, prefix it with prose, or both, so
    the fence is stripped when present and otherwise the outermost array
    is located by bracket. Returns [] if nothing parseable is found.
    """
    if not raw:
        return []

    text = raw.strip()

    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()

    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end < start:
        return []

    try:
        parsed = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        logger.warning("Anomaly detection: model returned unparseable JSON")
        return []

    return parsed if isinstance(parsed, list) else []


def normalize_anomaly(raw: dict) -> dict | None:
    """
    Validate one LLM-proposed anomaly.

    Everything here originates from a language model, so nothing is
    trusted: missing fields drop the row, and an invented severity falls
    back to 'medium' rather than violating the table's CHECK constraint.
    """
    if not isinstance(raw, dict):
        return None

    title = raw.get("title")
    description = raw.get("description")
    if not title or not description:
        return None

    severity = raw.get("severity")
    if severity not in VALID_SEVERITIES:
        severity = "medium"

    trace_ids = raw.get("affected_trace_ids")
    if not isinstance(trace_ids, list):
        trace_ids = []

    return {
        "severity": severity,
        "title": str(title)[:60],
        "description": str(description)[:200],
        "affected_trace_ids": [str(t) for t in trace_ids],
    }


def run_anomaly_detection(team_id: str) -> int:
    """
    Analyze a team's recent traces and store what the model finds.

    Runs as a background task. Returns the number of anomalies stored,
    which the tests assert on.
    """
    client = get_groq_client()
    if client is None:
        return 0

    try:
        traces = (
            supabase.table("traces")
            .select(
                "id, model, latency_ms, cost_usd, status, "
                "error_message, feature_name, created_at"
            )
            .eq("team_id", team_id)
            .order("created_at", desc=True)
            .limit(ANALYSIS_WINDOW)
            .execute()
        ).data

        if len(traces) < MIN_TRACES_TO_ANALYZE:
            logger.info(
                "Anomaly detection: only %d trace(s) for team %s, skipping",
                len(traces), team_id,
            )
            return 0

        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{
                "role": "user",
                "content": PROMPT_TEMPLATE.format(
                    traces=json.dumps(traces, indent=2, default=str)
                ),
            }],
            max_tokens=1000,
            temperature=0.1,  # low — we want consistent JSON, not creativity
        )

        found = extract_json_array(response.choices[0].message.content)

        stored = 0
        for candidate in found:
            anomaly = normalize_anomaly(candidate)
            if anomaly is None:
                continue

            supabase.table("anomalies").insert({
                "team_id": team_id,
                "resolved": False,
                **anomaly,
            }).execute()
            stored += 1

        logger.info(
            "Anomaly detection: stored %d anomal%s for team %s",
            stored, "y" if stored == 1 else "ies", team_id,
        )
        return stored

    except Exception as exc:  # noqa: BLE001 — a background task must not crash the worker
        logger.exception("Anomaly detection failed for team %s: %s", team_id, exc)
        return 0
