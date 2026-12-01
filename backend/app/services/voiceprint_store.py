"""Voiceprint storage in Supabase (table public.voiceprints).

Calls Supabase's REST API (PostgREST) with the *caller's own* login token.
Row Level Security on the table only allows a user to touch their own row,
so the backend needs no service-role key and can't read anyone else's
voiceprint even by mistake.
"""
from dataclasses import dataclass
from typing import Optional
import httpx
import numpy as np


class VoiceprintStoreError(RuntimeError):
    """Supabase returned an unexpected response (not just "no voiceprint")."""


@dataclass
class Voiceprint:
    embedding: np.ndarray
    display_name: Optional[str]
    speech_seconds: Optional[float]
    audio_seconds: Optional[float]
    pipeline_version: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class VoiceprintStore:
    def __init__(
        self,
        supabase_url: str,
        anon_key: str,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.table_url = f"{supabase_url.rstrip('/')}/rest/v1/voiceprints"
        self.anon_key = anon_key
        self.transport = transport  # tests pass a fake one

    def _headers(self, token: str, prefer: Optional[str] = None) -> dict:
        headers = {"apikey": self.anon_key, "Authorization": f"Bearer {token}"}
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=10.0, transport=self.transport)

    @staticmethod
    def _owner_filter(user_id: str) -> dict:
        # httpx URL-encodes params itself; encoding here too would double it
        return {"user_id": f"eq.{user_id}"}

    async def save(
        self,
        token: str,
        user_id: str,
        embedding: np.ndarray,
        *,
        pipeline_version: str,
        display_name: Optional[str] = None,
        speech_seconds: Optional[float] = None,
        audio_seconds: Optional[float] = None,
    ) -> None:
        """Create or replace the user's voiceprint (re-enrolling overwrites it)."""
        row = {
            "user_id": user_id,
            "embedding": [float(x) for x in np.asarray(embedding).reshape(-1)],
            "display_name": display_name,
            "speech_seconds": speech_seconds,
            "audio_seconds": audio_seconds,
            "pipeline_version": pipeline_version,
        }
        async with self._client() as client:
            response = await client.post(
                self.table_url,
                params={"on_conflict": "user_id"},
                headers=self._headers(token, "resolution=merge-duplicates,return=minimal"),
                json=row,
            )
        if response.status_code not in (200, 201, 204):
            raise VoiceprintStoreError(f"save failed: HTTP {response.status_code} {response.text[:200]}")

    async def get(self, token: str, user_id: str) -> Optional[Voiceprint]:
        """The user's voiceprint, or None if they haven't enrolled."""
        async with self._client() as client:
            response = await client.get(
                self.table_url,
                params={**self._owner_filter(user_id), "select": "*"},
                headers=self._headers(token),
            )
        if response.status_code != 200:
            raise VoiceprintStoreError(f"get failed: HTTP {response.status_code} {response.text[:200]}")
        rows = response.json()
        if not rows:
            return None
        row = rows[0]
        embedding = np.asarray(row["embedding"], dtype=np.float32)
        if embedding.shape != (192,):
            raise VoiceprintStoreError(f"stored embedding has shape {embedding.shape}, expected (192,)")
        return Voiceprint(
            embedding=embedding,
            display_name=row.get("display_name"),
            speech_seconds=row.get("speech_seconds"),
            audio_seconds=row.get("audio_seconds"),
            pipeline_version=row["pipeline_version"],
            created_at=row.get("created_at"),
            updated_at=row.get("updated_at"),
        )

    async def delete(self, token: str, user_id: str) -> bool:
        """Delete the user's voiceprint. False if there was none."""
        async with self._client() as client:
            response = await client.delete(
                self.table_url,
                params=self._owner_filter(user_id),
                headers=self._headers(token, "return=representation"),
            )
        if response.status_code != 200:
            raise VoiceprintStoreError(f"delete failed: HTTP {response.status_code} {response.text[:200]}")
        return bool(response.json())


_store: Optional[VoiceprintStore] = None


def get_voiceprint_store() -> VoiceprintStore:
    global _store
    if _store is None:
        from ..config import get_settings

        settings = get_settings()
        _store = VoiceprintStore(settings.next_public_supabase_url, settings.next_public_supabase_anon_key)
    return _store
