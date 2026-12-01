"""VoiceprintStore tests. HTTP is faked with httpx.MockTransport: no Supabase needed."""
import json

import httpx
import numpy as np
import pytest

from app.services.voiceprint_store import VoiceprintStore, VoiceprintStoreError

URL = "http://supabase.test"
USER = "11111111-2222-3333-4444-555555555555"
EMB = np.linspace(-1, 1, 192, dtype=np.float32)
ROW = {
    "user_id": USER, "embedding": EMB.tolist(), "display_name": "Test",
    "speech_seconds": 12.5, "audio_seconds": 15.0, "pipeline_version": "v1",
    "created_at": "2026-12-01T00:00:00Z", "updated_at": "2026-12-01T00:00:00Z",
}


def store_returning(status, body=None, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status)
    return VoiceprintStore(URL, "anon-key", transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_save_upserts_with_the_callers_token():
    seen = []
    await store_returning(201, seen=seen).save(
        "user-jwt", USER, EMB, pipeline_version="v1", display_name="Test",
        speech_seconds=12.5, audio_seconds=15.0,
    )
    (req,) = seen
    assert req.method == "POST"
    assert req.url.path == "/rest/v1/voiceprints"
    assert req.url.params["on_conflict"] == "user_id"
    assert req.headers["Authorization"] == "Bearer user-jwt"  # user's token, not a service key
    assert req.headers["apikey"] == "anon-key"
    assert "merge-duplicates" in req.headers["Prefer"]       # re-enrolling replaces the row
    body = json.loads(req.content)
    assert body["user_id"] == USER
    assert len(body["embedding"]) == 192
    assert body["pipeline_version"] == "v1"


@pytest.mark.asyncio
async def test_get_returns_voiceprint_for_the_user():
    seen = []
    vp = await store_returning(200, [ROW], seen).get("user-jwt", USER)
    assert seen[0].url.params["user_id"] == f"eq.{USER}"
    assert vp.embedding.shape == (192,)
    assert np.allclose(vp.embedding, EMB)
    assert vp.pipeline_version == "v1"
    assert vp.speech_seconds == 12.5


@pytest.mark.asyncio
async def test_get_returns_none_when_not_enrolled():
    # RLS hides other users' rows too, so "not mine" also looks like this
    assert await store_returning(200, []).get("user-jwt", USER) is None


@pytest.mark.asyncio
async def test_get_rejects_a_corrupt_embedding():
    with pytest.raises(VoiceprintStoreError, match="shape"):
        await store_returning(200, [{**ROW, "embedding": [0.1, 0.2]}]).get("user-jwt", USER)


@pytest.mark.asyncio
async def test_delete_reports_whether_a_row_was_removed():
    assert await store_returning(200, [ROW]).delete("user-jwt", USER) is True
    assert await store_returning(200, []).delete("user-jwt", USER) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["save", "get", "delete"])
@pytest.mark.parametrize("status", [401, 403, 500])
async def test_errors_raise_instead_of_looking_like_no_voiceprint(method, status):
    store = store_returning(status, {"message": "nope"})
    call = {
        "save": lambda: store.save("t", USER, EMB, pipeline_version="v1"),
        "get": lambda: store.get("t", USER),
        "delete": lambda: store.delete("t", USER),
    }[method]
    with pytest.raises(VoiceprintStoreError):
        await call()


@pytest.mark.asyncio
async def test_user_id_reaches_supabase_intact_and_cannot_add_params():
    seen = []
    await store_returning(200, [], seen).get("t", "a,b&select=secret")
    params = seen[0].url.params
    assert params["user_id"] == "eq.a,b&select=secret"  # encoded once, decoded back exactly
    assert params["select"] == "*"                       # the & did not inject a parameter
