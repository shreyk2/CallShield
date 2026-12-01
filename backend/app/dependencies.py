"""Login checks for API requests.

The backend asks the Supabase project itself who a login token belongs to
(GET /auth/v1/user). That works however the project signs its tokens
(shared secret or asymmetric keys, now or after a key rotation), so the only
configuration needed is the project URL and its public (anon/publishable) key.
No JWT secret lives on the backend.
"""
import os
from dataclasses import dataclass
from typing import Optional

import httpx
from dotenv import load_dotenv
from fastapi import Header, HTTPException

load_dotenv()

SUPABASE_URL = os.getenv("NEXT_PUBLIC_SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "")

# Tests swap in an httpx.MockTransport so no real Supabase is needed
_auth_transport: Optional[httpx.AsyncBaseTransport] = None


@dataclass(frozen=True)
class AuthUser:
    id: str           # Supabase auth user id (UUID): the stable key for per-user data
    email: Optional[str]
    token: str        # raw access token, forwarded to Supabase so Row Level Security applies


async def _decode(authorization: str) -> AuthUser:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Invalid authentication header format")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Invalid authentication header format")

    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(status_code=500, detail="Server misconfiguration: Supabase URL or key missing")

    try:
        async with httpx.AsyncClient(timeout=10.0, transport=_auth_transport) as client:
            response = await client.get(
                f"{SUPABASE_URL}/auth/v1/user",
                headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as e:
        print(f"Auth error: could not reach Supabase: {e}")
        raise HTTPException(status_code=503, detail="Login service unavailable. Please try again.")

    if response.status_code in (401, 403):
        # Expired, revoked, forged, or from another project
        raise HTTPException(status_code=401, detail="Invalid or expired login. Please sign in again.")
    if response.status_code != 200:
        print(f"Auth error: Supabase returned HTTP {response.status_code}: {response.text[:200]}")
        raise HTTPException(status_code=503, detail="Login service unavailable. Please try again.")

    user = response.json()
    if not user.get("id"):
        raise HTTPException(status_code=401, detail="Invalid or expired login. Please sign in again.")
    return AuthUser(id=user["id"], email=user.get("email"), token=token)


async def get_current_user(authorization: str = Header(...)) -> AuthUser:
    """The logged-in user: id for data access, email for display, token for Supabase."""
    return await _decode(authorization)


async def verify_token(authorization: str = Header(...)) -> str:
    """Display identity of the logged-in user (email, falling back to the user id)."""
    user = await _decode(authorization)
    return user.email or user.id
