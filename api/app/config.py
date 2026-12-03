from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration comes from environment variables (or a .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://cracker:cracker@localhost:5432/cracker"
    jwt_secret: str = "dev-only-secret-change-me-in-production-0000"
    jwt_ttl_minutes: int = 60 * 24 * 7
    cors_origins: list[str] = ["http://localhost:5173"]

    # Files (CVs, audio chunks) live behind the storage interface; "local" writes under storage_dir.
    storage_backend: str = "local"
    storage_dir: str = "./data"

    # Voice provider: "openai" in real use, "fake" for local development and tests without keys.
    voice_provider: str = "fake"
    openai_api_key: str | None = None
    openai_realtime_model: str = "gpt-realtime-2.1-mini"
    openai_realtime_voice: str = "marin"
    vad_silence_ms: int = 900

    # Monthly voice minutes per user. The API reserves a session's full duration when it starts.
    monthly_minutes_quota: int = 600

    # Sessions without a heartbeat for this long are paused by the worker's sweeper.
    heartbeat_timeout_seconds: int = 60
    # Grace period after the timer hits zero so the candidate can finish the idea.
    overtime_grace_seconds: int = 30

    max_upload_mb: int = 10

    # Code sandbox gateway (Go, in front of Piston). "fake" is for tests only.
    runner_url: str = "http://localhost:8092"
    max_runs_per_session: int = 80

    # Job queue: "river" inserts into River's tables; "memory" is for tests.
    queue_backend: str = "river"


@lru_cache
def get_settings() -> Settings:
    return Settings()
