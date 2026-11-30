"""Application configuration"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    
    # CORS
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    
    # Audio settings
    sample_rate: int = 16000
    audio_chunk_size: int = 16000  # 1 second at 16kHz
    
    # Speaker verification
    embedding_model: str = "speechbrain/spkrec-ecapa-voxceleb"
    match_threshold: float = 0.8  # Cosine similarity threshold for SAFE
    
    # Deepfake detection - Aurigin.AI (active)
    fake_threshold: float = 0.2  # Probability threshold for SAFE
    aurigin_api_url: str = "https://aurigin.ai/api-ext"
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
    
    # Data paths
    data_dir: str = "../data"
    enrollments_dir: str = "../data/enrollments"
    embeddings_dir: str = "../data/embeddings"
    

@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance"""
    return Settings()
