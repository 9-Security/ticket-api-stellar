"""Environment settings for on-prem Darktrace report."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    darktrace_base_url: str = Field(description="e.g. https://darktrace-host.local")
    darktrace_public_token: str = ""
    darktrace_private_token: str = ""
    darktrace_tls_verify: bool = True
    darktrace_timeout_seconds: float = 120.0

    report_client_name: str = "Customer"
    report_timezone: str = "Asia/Taipei"
    report_output_dir: str = "reports"
    report_logo_path: str | None = None


def get_settings() -> Settings:
    return Settings()
