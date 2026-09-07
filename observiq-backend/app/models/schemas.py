from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional

# ═══════════════════════════════
# TEAMS
# ═══════════════════════════════

class TeamRegister(BaseModel):
    name: str
    email: EmailStr

class TeamRegisterResponse(BaseModel):
    id: str
    name: str
    email: str
    api_key: str
    api_key_prefix: str
    plan: str
    created_at: datetime
    message: str

class TeamInfo(BaseModel):
    id: str
    name: str
    email: str
    api_key_prefix: str
    plan: str
    created_at: datetime

class HealthResponse(BaseModel):
    status: str
    version: str
    database: str

# ═══════════════════════════════
# TRACES
# ═══════════════════════════════

class TraceCreate(BaseModel):
    """
    One AI call, as sent by the SDK.

    Everything but `model` is optional: not every caller tracks cost or
    tokens, and a trace with only timing is still worth recording.
    """
    model: str
    input: Optional[str] = None
    output: Optional[str] = None
    prompt_tokens: Optional[int] = 0
    completion_tokens: Optional[int] = 0
    latency_ms: Optional[int] = 0
    cost_usd: Optional[float] = 0.0
    status: Optional[str] = "success"
    error_message: Optional[str] = None

    # Optional attribution — lets the dashboard group by feature or user.
    feature_name: Optional[str] = None
    user_identifier: Optional[str] = None


class TraceResponse(BaseModel):
    """A stored trace, as returned by the API."""
    id: str
    team_id: str
    model: str
    input: Optional[str]
    output: Optional[str]
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    cost_usd: float
    status: str
    error_message: Optional[str]
    feature_name: Optional[str]
    user_identifier: Optional[str]
    created_at: datetime


class TracesListResponse(BaseModel):
    """A page of traces plus the total count, for pagination."""
    traces: list[TraceResponse]
    total: int
    page: int
    limit: int