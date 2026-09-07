from fastapi import APIRouter

from app.database import supabase
from app.models.schemas import HealthResponse

router = APIRouter()

VERSION = "0.5.0"


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """
    Liveness plus a database round trip.

    Always returns 200 so a transient database problem doesn't cause the
    platform to restart the container; read the `database` field to tell
    healthy from degraded.
    """
    try:
        supabase.table("teams").select("id").limit(1).execute()
        db_status = "connected"
    except Exception as exc:  # noqa: BLE001
        db_status = f"error: {exc}"

    return HealthResponse(status="ok", version=VERSION, database=db_status)
