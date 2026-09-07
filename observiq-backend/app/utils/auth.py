from typing import Optional

from fastapi import Header, HTTPException

from app.database import supabase
from app.utils.api_keys import hash_api_key

UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


async def get_current_team(authorization: Optional[str] = Header(default=None)) -> dict:
    """
    Resolve the caller's team from their API key.

    Declared as Optional so a missing header returns 401 rather than
    FastAPI's default 422 — an unauthenticated request is an auth
    failure, not a malformed one.

    Only the SHA-256 hash of a key is ever stored, so a database dump
    cannot be replayed against the API.
    """
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail="Missing Authorization header. Format: Bearer oiq_your_key",
            headers=UNAUTHORIZED,
        )

    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Format: Authorization: Bearer oiq_your_key",
            headers=UNAUTHORIZED,
        )

    raw_key = authorization[len("Bearer "):].strip()

    if not raw_key.startswith("oiq_"):
        raise HTTPException(
            status_code=401,
            detail="Invalid API key format. Keys start with oiq_",
            headers=UNAUTHORIZED,
        )

    result = (
        supabase.table("teams")
        .select("*")
        .eq("api_key_hash", hash_api_key(raw_key))
        .execute()
    )

    if not result.data:
        raise HTTPException(
            status_code=401,
            detail="Invalid API key",
            headers=UNAUTHORIZED,
        )

    return result.data[0]
