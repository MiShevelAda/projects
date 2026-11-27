"""Settings from the environment. Every name is documented in ../.env.example."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    eval_mode: bool = True
    retention_days: int = 30
    delete_raw_after_processing: bool = True
    max_upload_mb: int = 2048
    data_dir: Path = Path("/data")
    redis_url: str = ""
    database_url: str = ""
    jwt_secret: str = ""
    cookie_secure: bool = False
    session_hours: int = 72
    admin_email: str = ""
    admin_password: str = ""
    anthropic_api_key: str = ""
    whisper_model: str = "small"
    migrate_on_start: bool = True
    daily_call_limit: int = 10
    max_running_jobs: int = 2
    max_chunk_mb: int = 8
    login_attempts: int = 10
    login_window_s: int = 900
    login_account_attempts: int = 20
    login_ip_attempts: int = 50
    hash_concurrency: int = 4
    user_quota_mb: int = 6144
    max_media_duration_s: int = 7200
    max_video_width: int = 4096
    max_video_height: int = 4096
    raw_failed_retention_days: int = 3
    stop_wait_s: float = 15.0

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'sixthai.db'}"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def demo_mode(self) -> bool:
        return not self.anthropic_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
