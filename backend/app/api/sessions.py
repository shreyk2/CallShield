"""Session API endpoints"""
from fastapi import APIRouter, HTTPException, Depends
from ..models.schemas import SessionCreate, SessionResponse, RiskResponse, RiskStatus, RiskFactor
from ..services import get_session_manager
from ..services.risk_engine import RiskEngine
from ..dependencies import AuthUser, get_current_user
from ..services.voiceprint_store import VoiceprintStoreError, get_voiceprint_store

router = APIRouter(prefix="/sessions", tags=["sessions"])

# Initialize risk engine
risk_engine = RiskEngine()


@router.post("", response_model=SessionResponse)
async def create_session(user: AuthUser = Depends(get_current_user)):
    """
    Create a new call session for the logged-in user.

    Loads the caller's voiceprint once here (this request carries their login
    token), so the live audio loop never needs database access.
    Returns session_id and initial agent prompt.
    """
    try:
        voiceprint = await get_voiceprint_store().get(user.token, user.id)
    except VoiceprintStoreError as e:
        print(f"✗ Voiceprint store error: {e}")
        raise HTTPException(status_code=503, detail="Voiceprint storage is unavailable. Please try again.")
    if voiceprint is None:
        # Without a voiceprint every voice check would read as an impostor
        raise HTTPException(status_code=409, detail="Enroll your voice first, then start the call.")

    user_id = user.email or user.id  # display identity, as before
    session_manager = get_session_manager()
    session = session_manager.create_session(user_id=user_id, voiceprint=voiceprint.embedding)
    
    # Generate agent greeting
    agent_prompt = (
        "Hello, this is SecureBank customer support. "
        "How can I help you today?"
    )
    
    return SessionResponse(
        session_id=session.session_id,
        user_id=user_id,
        agent_prompt=agent_prompt,
    )


@router.get("/{session_id}/risk", response_model=RiskResponse)
async def get_risk(session_id: str):
    """
    Get current risk assessment for session.
    
    Returns voice match score, synthetic likelihood, and overall risk status.
    """
    # Get session manager
    session_manager = get_session_manager()
    
    # Get session
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    # Combine all three signals into one verdict with reasons
    assessment = risk_engine.assess(
        match_scores=session.match_scores,
        fake_scores=session.fake_scores,
        se_results=session.se_results,
    )

    # The se_* fields show the same worst-so-far result the verdict used
    se = assessment.social_engineering

    return RiskResponse(
        match_score=risk_engine.normalize_to_100(assessment.mean_match),
        fake_score=risk_engine.normalize_to_100(assessment.mean_fake),
        status=assessment.status,
        status_reason=assessment.reason,
        se_risk_score=se["risk_score"] if se else 0,
        se_risk_level=se["risk_level"] if se else "SAFE",
        se_flagged_phrases=se["flagged_phrases"] if se else [],
        se_reason=se["reason"] if se else "",
        factors=[RiskFactor(**vars(f)) for f in assessment.factors],
    )


@router.get("/{session_id}/status")
async def get_session_status(session_id: str):
    """
    Get session status (active/inactive).
    
    Returns whether the session is still active or has been closed.
    """
    # Get session manager
    session_manager = get_session_manager()
    
    # Get session
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    return {
        "session_id": session_id,
        "user_id": session.user_id,
        "active": session.active,
        "start_time": session.start_time,
        "elapsed_time": session.elapsed_time
    }


@router.get("/{session_id}/export-audio")
async def export_audio(session_id: str):
    """
    Export caller audio buffer to WAV file for verification.
    
    This is a debug endpoint to verify audio capture is working correctly.
    """
    from fastapi.responses import FileResponse
    from ..services.audio_utils import export_audio_to_wav, get_audio_info
    import tempfile
    import os
    
    # Get session manager
    session_manager = get_session_manager()
    
    # Get session
    session = session_manager.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    # Check if there's audio to export
    if not session.caller_audio:
        raise HTTPException(status_code=400, detail="No caller audio captured yet")
    
    # Get audio info
    info = get_audio_info(session.caller_audio)
    print(f"Exporting audio: {info}")
    
    # Create temporary WAV file
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.wav')
    temp_path = temp_file.name
    temp_file.close()
    
    # Export to WAV
    export_audio_to_wav(session.caller_audio, temp_path)
    
    # Return file
    return FileResponse(
        temp_path,
        media_type="audio/wav",
        filename=f"caller_audio_{session_id[:8]}.wav",
        headers={
            "X-Audio-Duration": str(info["duration_seconds"]),
            "X-Audio-Chunks": str(info["num_chunks"]),
        }
    )
