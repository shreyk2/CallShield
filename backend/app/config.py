"""Application configuration"""
import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings"""
    model_config = SettingsConfigDict(env_file=".env", extra="allow", case_sensitive=False)
    
    # Application
    app_name: str = "CallShield"
    app_version: str = "0.1.0"
    debug: bool = True
    
    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    
    # CORS: which websites may call this API. In deployment set CORS_ORIGINS to
    # the frontend's URL(s), comma-separated or as a JSON list, e.g.
    #   CORS_ORIGINS=https://callshield.vercel.app,http://localhost:3000
    #   CORS_ORIGINS=["https://callshield.vercel.app", "http://localhost:3000"]
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000", "http://localhost:5173"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            text = value.strip()
            items = json.loads(text) if text.startswith("[") else text.split(",")
            # A trailing slash would never match a browser's Origin header
            return [str(o).strip().rstrip("/") for o in items if str(o).strip()]
        return value
    
    # Audio settings
    sample_rate: int = 16000
    audio_chunk_size: int = 16000  # 1 second at 16kHz
    
    # Speaker verification
    embedding_model: str = "speechbrain/spkrec-ecapa-voxceleb"
    match_threshold: float = 0.8  # Cosine similarity threshold for SAFE
    
    # Deepfake detection - Aurigin.AI (active)
    fake_threshold: float = 0.2  # Probability threshold for SAFE
    aurigin_api_url: str = "https://api.aurigin.ai/v1"
    aurigin_api_key: str = ""
    
    # Deepfake detection - Undetectable.AI (backup)
    undetectable_api_url: str = ""
    undetectable_api_key: str = ""
    undetectable_user_id: str = ""
    
    # Auth Supabase
    next_public_supabase_url: str = ""
    next_public_supabase_anon_key: str = ""
    supabase_jwt_secret: str = ""
    
    # Fish Audio TTS
    fish_audio_api_key: str = ""
    fish_audio_model: str = "fish-speech-1.5"
    fish_audio_reference_id: str = ""  # Optional: for voice cloning

    # OpenAI (for Whisper transcription)
    openai_api_key: str = ""
    
    # Google Gemini (for social engineering analysis)
    gemini_api_key: str = ""
    # gemini-2.5-flash was retired. flash-lite answers in ~1s vs 3-9s for flash,
    # which matters for a check that runs every 8s. Override via GEMINI_MODEL.
    gemini_model: str = "gemini-3.5-flash-lite"
    
    # Session management
    max_sessions: int = 100
    session_timeout_seconds: int = 300
    
    # Voiceprints are stored in Supabase (public.voiceprints), not on disk
    

@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance"""
    return Settings()
