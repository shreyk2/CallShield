"""Auth dependency tests with locally signed HS256 tokens (no Supabase needed)."""
import time

import jwt
import pytest
from fastapi import HTTPException

import app.dependencies as deps

SECRET = "test-secret-for-unit-tests-only-32b"
USER_ID = "11111111-2222-3333-4444-555555555555"


def token(**claims):
    payload = {"sub": USER_ID, "aud": "authenticated", "exp": int(time.time()) + 600, **claims}
    return jwt.encode(payload, SECRET, algorithm="HS256")


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(deps, "SUPABASE_JWT_SECRET", SECRET)


@pytest.mark.asyncio
async def test_current_user_has_id_email_and_raw_token():
    t = token(email="a@b.test")
    user = await deps.get_current_user(f"Bearer {t}")
    assert user == deps.AuthUser(id=USER_ID, email="a@b.test", token=t)


@pytest.mark.asyncio
async def test_verify_token_still_returns_email_then_falls_back_to_id():
    assert await deps.verify_token(f"Bearer {token(email='a@b.test')}") == "a@b.test"
    assert await deps.verify_token(f"Bearer {token()}") == USER_ID


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "header, detail",
    [
        ("Token abc", "Invalid authentication header format"),
        (f"Bearer {token(exp=int(time.time()) - 10)}", "Token has expired"),
        (f"Bearer {jwt.encode({'sub': USER_ID, 'aud': 'authenticated'}, 'wrong-secret-wrong-secret-wrong-32', algorithm='HS256')}",
         "Invalid authentication token"),
        (f"Bearer {token(aud='anon')}", "Invalid authentication token"),
    ],
)
async def test_bad_tokens_are_401(header, detail):
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user(header)
    assert err.value.status_code == 401
    assert err.value.detail == detail


@pytest.mark.asyncio
async def test_missing_secret_is_a_500_not_a_misleading_401(monkeypatch):
    # The catch-all used to turn this deliberate 500 into "Authentication failed" (401)
    monkeypatch.setattr(deps, "SUPABASE_JWT_SECRET", None)
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user(f"Bearer {token()}")
    assert err.value.status_code == 500
