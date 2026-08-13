"""Central settings, loaded from environment / .env via pydantic-settings.

Every knob the spec calls out as "configurable" (threshold, retention, concurrency caps,
rate limits) lives here so it can be tuned without touching application code.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    openai_vision_model: str = "gpt-4o"
    anthropic_vision_model: str = "claude-sonnet-5"

    azure_document_intelligence_endpoint: str = ""
    azure_document_intelligence_key: str = ""

    default_auto_approve_threshold: int = 90
    review_band_width: int = 10

    max_concurrent_extractions: int = 4
    max_concurrent_per_session: int = 2

    upload_rate_limit: str = "30/minute"
    extract_rate_limit: str = "10/minute"

    file_retention_days: int = 30
    max_upload_mb: int = 50

    database_url: str = "sqlite:///./data/grn.db"
    upload_dir: str = "./storage/uploads"
    accuracy_log_path: str = "./data/accuracy_log.jsonl"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def upload_dir_path(self) -> Path:
        p = BASE_DIR / self.upload_dir if not Path(self.upload_dir).is_absolute() else Path(self.upload_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def accuracy_log_file(self) -> Path:
        p = BASE_DIR / self.accuracy_log_path if not Path(self.accuracy_log_path).is_absolute() else Path(self.accuracy_log_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()
