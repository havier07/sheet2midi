from pathlib import Path
from typing import Literal

from pydantic import PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def omr_deadline(page_count: int, configured_seconds: int = 180) -> int:
    """Scale the historical default per job, respecting explicit CPU limits."""
    if configured_seconds != 180:
        return configured_seconds
    return 90 + 30 * max(1, page_count)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8")

    app_mode: Literal["local", "cloud"] = "local"
    data_dir: Path = Path("./data")
    max_upload_mb: PositiveInt = 25
    max_pages_per_job: PositiveInt = 30
    artifact_ttl_hours: PositiveInt = 24
    omr_timeout_cpu_sec: PositiveInt = 180
    omr_timeout_gpu_sec: PositiveInt = 30
    max_concurrent_omr_jobs: PositiveInt = 1
    gpu_monthly_budget_sec: PositiveInt = 120000
    gpu_monthly_budget_usd: PositiveInt = 30
    gpu_t4_micro_usd_sec: PositiveInt = 250
    gpu_l4_micro_usd_sec: PositiveInt = 350
    modal_app: str = "sheet2midi"
    modal_function: str = "homr_t4"
    modal_gpu: Literal["T4", "L4"] = "T4"
    modal_token_id: SecretStr = SecretStr("")
    modal_token_secret: SecretStr = SecretStr("")
    r2_endpoint_url: str = ""
    r2_region: str = "auto"
    r2_bucket: str = ""
    r2_access_key_id: SecretStr = SecretStr("")
    r2_secret_access_key: SecretStr = SecretStr("")
    neon_database_url: SecretStr = SecretStr("")
    upstash_redis_rest_url: str = ""
    upstash_redis_rest_token: SecretStr = SecretStr("")
    musescore_cli_path: Path | None = None
    audiveris_cli_path: Path | None = None
    tesseract_cli_path: Path | None = None
    homr_python_path: Path | None = None
    rate_limit_per_minute: PositiveInt = 120
    rate_limit_burst: PositiveInt = 40
    api_key: SecretStr = SecretStr("")
    webhook_secret: SecretStr = SecretStr("")
    cors_origins: str = "http://localhost:5173"

    @field_validator("musescore_cli_path", "audiveris_cli_path", "tesseract_cli_path",
                     "homr_python_path", mode="before")
    @classmethod
    def empty_path(cls, value):
        return value or None

    @property
    def storage_root(self) -> Path:
        return (ROOT / self.data_dir).resolve()

    @property
    def allowed_origins(self) -> list[str]:
        return [s.strip() for s in self.cors_origins.split(",") if s.strip()]
