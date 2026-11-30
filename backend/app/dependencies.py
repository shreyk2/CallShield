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

async def verify_token(authorization: str = Header(...)):
    if not SUPABASE_JWT_SECRET or SUPABASE_JWT_SECRET == "your_jwt_secret_here":
        # Fallback for development if secret is not set
        # For now, we might want to allow it to pass or fail. 
        # Let's fail to prompt the user to fix it.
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
        # Prefer email for display purposes in this demo, fallback to UUID
        return payload.get('email', payload['sub'])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    except Exception as e:
        print(f"Auth error: {e}")
        raise HTTPException(status_code=401, detail="Authentication failed")
