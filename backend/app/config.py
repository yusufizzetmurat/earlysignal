from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KAP_", env_file=REPO_ROOT / ".env", extra="ignore"
    )

    data_dir: Path = REPO_ROOT / "data"
    database_url: str = "postgresql+asyncpg://filings:filings@localhost:5432/filings"
    cors_origins: list[str] = ["http://localhost:3000"]

    base_url: str = "https://www.kap.org.tr"
    user_agent: str = "kap-filings-explorer/1.0"
    min_delay_s: float = Field(2.0, ge=2.0)
    timeout_s: float = Field(30.0, gt=0)
    request_deadline_s: float = Field(60.0, gt=0)
    max_retries: int = Field(4, ge=0, le=10)
    backoff_base_s: float = Field(2.0, gt=0)
    retry_after_cap_s: float = Field(120.0, gt=0)


def get_settings() -> Settings:
    return Settings()
