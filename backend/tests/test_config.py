"""Settings parsing that deployment depends on."""
from app.config import Settings


def test_cors_origins_from_comma_separated_env(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://callshield.vercel.app/, http://localhost:3000 ,")
    s = Settings(_env_file=None)
    assert s.cors_origins == ["https://callshield.vercel.app", "http://localhost:3000"]


def test_cors_origins_json_list_still_works(monkeypatch):
    # The format .env.example has always used
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:3000", "http://localhost:5173"]')
    s = Settings(_env_file=None)
    assert s.cors_origins == ["http://localhost:3000", "http://localhost:5173"]


def test_cors_origins_default_is_local_dev(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert "http://localhost:3000" in Settings(_env_file=None).cors_origins
