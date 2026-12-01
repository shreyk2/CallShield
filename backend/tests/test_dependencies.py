"""Auth dependency tests. Supabase's /auth/v1/user is faked with httpx.MockTransport."""
import httpx
import pytest
from fastapi import HTTPException

import app.dependencies as deps

USER_ID = "11111111-2222-3333-4444-555555555555"


def fake_supabase(monkeypatch, status=200, body=None, error=None, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        if error:
            raise error
        return httpx.Response(status, json=body if body is not None else {})
    monkeypatch.setattr(deps, "SUPABASE_URL", "https://project.supabase.test")
    monkeypatch.setattr(deps, "SUPABASE_ANON_KEY", "sb_publishable_test")
    monkeypatch.setattr(deps, "_auth_transport", httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_asks_the_project_who_the_token_belongs_to(monkeypatch):
    seen = []
    fake_supabase(monkeypatch, body={"id": USER_ID, "email": "a@b.test"}, seen=seen)
    user = await deps.get_current_user("Bearer user-token")

    assert user == deps.AuthUser(id=USER_ID, email="a@b.test", token="user-token")
    (req,) = seen
    assert str(req.url) == "https://project.supabase.test/auth/v1/user"
    assert req.headers["Authorization"] == "Bearer user-token"
    assert req.headers["apikey"] == "sb_publishable_test"  # public key only, no secret


@pytest.mark.asyncio
async def test_verify_token_returns_email_then_falls_back_to_id(monkeypatch):
    fake_supabase(monkeypatch, body={"id": USER_ID, "email": "a@b.test"})
    assert await deps.verify_token("Bearer t") == "a@b.test"
    fake_supabase(monkeypatch, body={"id": USER_ID})
    assert await deps.verify_token("Bearer t") == USER_ID


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_tokens_are_401(monkeypatch, status):
    fake_supabase(monkeypatch, status=status, body={"msg": "invalid JWT"})
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user("Bearer expired-or-forged")
    assert err.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("header", ["Token abc", "Bearer ", "abc"])
async def test_malformed_header_is_401_without_calling_supabase(monkeypatch, header):
    seen = []
    fake_supabase(monkeypatch, body={"id": USER_ID}, seen=seen)
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user(header)
    assert err.value.status_code == 401
    assert seen == []


@pytest.mark.asyncio
async def test_supabase_down_is_503_not_401(monkeypatch):
    # "We couldn't check" must not look like "you're not logged in"
    fake_supabase(monkeypatch, error=httpx.ConnectError("unreachable"))
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user("Bearer t")
    assert err.value.status_code == 503


@pytest.mark.asyncio
async def test_unexpected_supabase_error_is_503(monkeypatch):
    fake_supabase(monkeypatch, status=500, body={"msg": "boom"})
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user("Bearer t")
    assert err.value.status_code == 503


@pytest.mark.asyncio
async def test_missing_config_is_a_500(monkeypatch):
    fake_supabase(monkeypatch, body={"id": USER_ID})
    monkeypatch.setattr(deps, "SUPABASE_ANON_KEY", "")
    with pytest.raises(HTTPException) as err:
        await deps.get_current_user("Bearer t")
    assert err.value.status_code == 500
