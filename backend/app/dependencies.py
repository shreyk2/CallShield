from dataclasses import dataclass
from typing import Optional

from fastapi import Header, HTTPException
import jwt
import os
from dotenv import load_dotenv

load_dotenv()

SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")
SUPABASE_URL = os.getenv("NEXT_PUBLIC_SUPABASE_URL", "").rstrip("/")

# Newer Supabase projects sign access tokens with asymmetric keys (ES256/RS256)
# and publish the public keys here. PyJWKClient caches them after the first fetch.
_jwks_client = None


def _get_jwks_client() -> jwt.PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        _jwks_client = jwt.PyJWKClient(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json")
    return _jwks_client

@dataclass(frozen=True)
class AuthUser:
    id: str           # Supabase auth user id (UUID): the stable key for per-user data
    email: Optional[str]
    token: str        # raw access token, forwarded to Supabase so Row Level Security applies


def _decode(authorization: str) -> AuthUser:
    if not SUPABASE_JWT_SECRET or SUPABASE_JWT_SECRET == "your_jwt_secret_here":
        print("WARNING: SUPABASE_JWT_SECRET is not set.")

    try:
        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Invalid authentication header format")

        token = authorization.split(" ")[1]

        alg = jwt.get_unverified_header(token).get("alg")

        if alg == "HS256":
            # Legacy Supabase projects: shared-secret signature.
            # If secret is missing, we can't verify signature securely.
            if not SUPABASE_JWT_SECRET:
                raise HTTPException(status_code=500, detail="Server misconfiguration: Missing JWT Secret")
            payload = jwt.decode(token, SUPABASE_JWT_SECRET, algorithms=["HS256"], audience="authenticated")
        else:
            # Asymmetric signing keys: verify against the project's published public keys.
            if not SUPABASE_URL:
                raise HTTPException(status_code=500, detail="Server misconfiguration: Missing Supabase URL")
            signing_key = _get_jwks_client().get_signing_key_from_jwt(token)
            payload = jwt.decode(token, signing_key.key, algorithms=["ES256", "RS256"], audience="authenticated")
        return AuthUser(id=payload["sub"], email=payload.get("email"), token=token)
    except HTTPException:
        raise  # keep deliberate errors (e.g. 500 misconfiguration) instead of turning them into 401s
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    except Exception as e:
        print(f"Auth error: {e}")
        raise HTTPException(status_code=401, detail="Authentication failed")


async def get_current_user(authorization: str = Header(...)) -> AuthUser:
    """The logged-in user: id for data access, email for display, token for Supabase."""
    return _decode(authorization)


async def verify_token(authorization: str = Header(...)) -> str:
    """Display identity of the logged-in user (email, falling back to the user id)."""
    user = _decode(authorization)
    return user.email or user.id
