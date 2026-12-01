"""Enrollment endpoints: create, read and delete the logged-in user's voiceprint.

Voiceprints live in Supabase (public.voiceprints). Every endpoint acts only
on the caller's own voiceprint: the user comes from the login token, and
Supabase's Row Level Security enforces the same rule on its side.
"""
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..dependencies import AuthUser, get_current_user
from ..services.audio_processor import AudioProcessor
from ..services.speech_filter import keep_speech
from ..services.voice_embedding import PIPELINE_VERSION, NotEnoughSpeech, get_voice_embedding
from ..services.voiceprint_store import VoiceprintStoreError, get_voiceprint_store

router = APIRouter(prefix="/enrollment", tags=["enrollment"])

audio_processor = AudioProcessor()
voice_embedding = get_voice_embedding()


class EnrollmentResponse(BaseModel):
    user_id: str
    name: str
    status: str
    message: str
    embedding_dimension: Optional[int] = None


class EnrollmentStatus(BaseModel):
    enrolled: bool
    name: Optional[str] = None
    speech_seconds: Optional[float] = None
    audio_seconds: Optional[float] = None
    pipeline_version: Optional[str] = None
    # False when the voiceprint was made by an older pipeline: re-enroll
    up_to_date: Optional[bool] = None
    updated_at: Optional[str] = None


def _store_unavailable(e: VoiceprintStoreError) -> HTTPException:
    print(f"✗ Voiceprint store error: {e}")
    return HTTPException(status_code=503, detail="Voiceprint storage is unavailable. Please try again.")


@router.post("/create", response_model=EnrollmentResponse)
async def create_enrollment(
    audio: UploadFile = File(...),
    name: str = Form(...),
    user: AuthUser = Depends(get_current_user),
):
    """
    Create or replace the logged-in user's voiceprint.

    Expects a WAV recording (16 kHz mono) with 10+ seconds of clear speech.
    """
    try:
        if not audio.filename.endswith(('.wav', '.mp3', '.m4a')):
            raise HTTPException(status_code=400, detail="Audio file must be WAV, MP3, or M4A format")

        audio_data = await audio.read()

        # Skip the 44-byte WAV header if present (the frontend sends 16 kHz mono PCM WAV)
        if audio_data.startswith(b'RIFF'):
            audio_data = audio_data[44:]

        chunk_size = 3200  # 100 ms at 16 kHz
        audio_chunks = [audio_data[i:i + chunk_size] for i in range(0, len(audio_data), chunk_size)]

        if len(audio_chunks) < 50:
            raise HTTPException(status_code=400, detail="Audio too short. Need at least 5 seconds of speech.")

        audio_tensor = audio_processor.concatenate_chunks(audio_chunks)

        # Pauses and background noise are removed before the embedding is computed
        try:
            embedding = voice_embedding.compute_embedding(audio_tensor)
        except NotEnoughSpeech:
            raise HTTPException(
                status_code=400,
                detail="Not enough speech detected. Please record again and speak for the full time.",
            )

        try:
            await get_voiceprint_store().save(
                user.token,
                user.id,
                embedding,
                pipeline_version=PIPELINE_VERSION,
                display_name=name,
                speech_seconds=round(keep_speech(audio_tensor).speech_seconds, 2),
                audio_seconds=round(len(audio_tensor) / 16000, 2),
            )
        except VoiceprintStoreError as e:
            raise _store_unavailable(e)

        return EnrollmentResponse(
            user_id=user.email or user.id,
            name=name,
            status="success",
            message=f"Successfully enrolled {name}",
            embedding_dimension=len(embedding),
        )

    except HTTPException:
        raise  # keep deliberate errors instead of turning them into 500s
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Enrollment failed: {str(e)}")


@router.get("/me", response_model=EnrollmentStatus)
async def my_enrollment(user: AuthUser = Depends(get_current_user)):
    """Whether the logged-in user has a voiceprint, and whether it is current."""
    try:
        vp = await get_voiceprint_store().get(user.token, user.id)
    except VoiceprintStoreError as e:
        raise _store_unavailable(e)
    if vp is None:
        return EnrollmentStatus(enrolled=False)
    return EnrollmentStatus(
        enrolled=True,
        name=vp.display_name,
        speech_seconds=vp.speech_seconds,
        audio_seconds=vp.audio_seconds,
        pipeline_version=vp.pipeline_version,
        up_to_date=vp.pipeline_version == PIPELINE_VERSION,
        updated_at=vp.updated_at,
    )


@router.delete("/me")
async def delete_my_enrollment(user: AuthUser = Depends(get_current_user)):
    """Delete the logged-in user's voiceprint."""
    try:
        deleted = await get_voiceprint_store().delete(user.token, user.id)
    except VoiceprintStoreError as e:
        raise _store_unavailable(e)
    if not deleted:
        raise HTTPException(status_code=404, detail="No voiceprint to delete")
    return {"status": "success", "message": "Voiceprint deleted"}
