from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    demo_mode: bool = True
    database_url: str = "sqlite:///./data/merchantsave.db"
    service_api_key: str = ""
    agent_api_key: str = ""
    web_origin: str = "http://localhost:3000"
    backend_url: str = "http://127.0.0.1:8000"
    voice_provider: str = "gemini_live"
    gemini_model: str = "gemini-3.8-live"
    google_api_key: str = ""
    livekit_url: str = ""
    livekit_public_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    store_transcripts: bool = True
    record_audio: bool = False
    max_call_minutes: int = 8
    max_daily_voice_minutes: int = 300
    max_retention_offers: int = 0
    require_call_consent: bool = True
    telephony_enabled: bool = False
    voice_end_silence_ms: int = 300

    def voice_readiness(self) -> dict:
        missing = [name for name in ("GOOGLE_API_KEY", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
                   if not getattr(self, name.lower())]
        return {"configured": not missing, "missing": missing, "model": self.gemini_model,
                "provider": self.voice_provider, "verified": False,
                "message": "Credentials configured; connect to verify access." if not missing
                else "Add LiveKit and Gemini credentials to enable live voice."}


@lru_cache
def get_settings() -> Settings:
    return Settings()
