from fastapi import APIRouter, Depends, HTTPException, Query

from app.database import supabase
from app.models.schemas import TraceCreate, TraceResponse, TracesListResponse
from app.utils.auth import get_current_team

router = APIRouter(prefix="/traces", tags=["Traces"])


@router.post("", response_model=TraceResponse, status_code=201)
async def create_trace(
    data: TraceCreate,
    team: dict = Depends(get_current_team),
):
    """
    Record one AI call.

    The team is resolved from the API key by the dependency, so a client
    can only ever write traces belonging to itself — team_id is never
    taken from the request body.
    """
    result = supabase.table("traces").insert({
        "team_id": team["id"],
        "model": data.model,
        "input": data.input,
        "output": data.output,
        "prompt_tokens": data.prompt_tokens,
        "completion_tokens": data.completion_tokens,
        "latency_ms": data.latency_ms,
        "cost_usd": data.cost_usd,
        "status": data.status,
        "error_message": data.error_message,
        "feature_name": data.feature_name,
        "user_identifier": data.user_identifier,
    }).execute()

    if not result.data:
        raise HTTPException(status_code=500, detail="Failed to save trace")

    return result.data[0]


@router.get("", response_model=TracesListResponse)
async def get_traces(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    team: dict = Depends(get_current_team),
):
    """
    This team's traces, newest first.

    `limit` is capped at 100: without a ceiling a client could ask for
    the entire table in one request and take the API down with it.
    """
    offset = (page - 1) * limit

    result = (
        supabase.table("traces")
        .select("*")
        .eq("team_id", team["id"])
        .order("created_at", desc=True)
        .range(offset, offset + limit - 1)
        .execute()
    )

    count_result = (
        supabase.table("traces")
        .select("id", count="exact")
        .eq("team_id", team["id"])
        .execute()
    )

    return TracesListResponse(
        traces=result.data,
        total=count_result.count or 0,
        page=page,
        limit=limit,
    )


@router.get("/{trace_id}", response_model=TraceResponse)
async def get_single_trace(
    trace_id: str,
    team: dict = Depends(get_current_team),
):
    """
    One trace in full.

    Filtered on team_id as well as id — without it, guessing a UUID would
    expose another tenant's prompts and completions.
    """
    result = (
        supabase.table("traces")
        .select("*")
        .eq("id", trace_id)
        .eq("team_id", team["id"])
        .execute()
    )

    if not result.data:
        raise HTTPException(status_code=404, detail="Trace not found")

    return result.data[0]
