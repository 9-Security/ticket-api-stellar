"""Stellar-only settings (no Cortex). Copied to app/config.py by deploy/export_stellar_tree.sh."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parent.parent


class JiraSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    jira_base_url: AnyHttpUrl | None = Field(default=None)
    jira_user_email: str | None = Field(default=None)
    jira_api_token: str | None = Field(default=None)
    jira_project_key: str | None = Field(default=None)
    jira_issue_type_name: str | None = Field(default=None)
    jira_issue_type_id: str | None = Field(default=None)
    jira_request_type_field: str = Field(default="customfield_10010")
    jira_request_type_value: str | None = Field(default=None)
    jira_service_desk_id: str | None = Field(default=None)

    @field_validator("jira_user_email", "jira_api_token", mode="before")
    @classmethod
    def _strip_jira_only(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or None

    @field_validator(
        "jira_project_key",
        "jira_issue_type_name",
        "jira_issue_type_id",
        "jira_request_type_field",
        "jira_request_type_value",
        "jira_service_desk_id",
        mode="before",
    )
    @classmethod
    def _strip_jira_project(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or None


@lru_cache
def get_jira_settings() -> JiraSettings:
    return JiraSettings()


class StellarSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    stellar_base_url: AnyHttpUrl | None = Field(default=None)
    stellar_api_key: str | None = Field(default=None)
    stellar_user_email: str | None = Field(default=None)
    stellar_tenant_id: str | None = Field(default=None)
    stellar_timeout_seconds: float = 60.0
    stellar_http_max_retries: int = Field(default=1, ge=0, le=5)
    stellar_tls_verify: bool = Field(default=True)
    stellar_jira_project_key: str = Field(default="AIXSOC")
    stellar_jira_issue_type_id: str = Field(default="10092")
    stellar_jira_severity_field: str = Field(default="customfield_10057")
    stellar_jira_status_field: str = Field(default="customfield_10061")
    stellar_jira_alert_name_field: str = Field(default="customfield_10122")
    stellar_jira_resolution_tag_field: str | None = Field(default="customfield_10201")
    stellar_resolution_tag_map_path: str = Field(default="config/stellar_resolution_tag_map.json")
    stellar_sync_state_db: str = Field(default="data/stellar_sync_state.sqlite")
    stellar_case_id_prefix: str = Field(default="XSOC")
    stellar_case_id_timezone: str = Field(default="Asia/Taipei")
    stellar_case_id_jira_field: str = Field(default="customfield_10060")
    stellar_summary_template: str = Field(default="[{severity}][{event_name}][{customer_code}]")
    stellar_default_customer_code: str | None = Field(default=None)
    stellar_tenants_path: str = Field(default="config/stellar_tenants.json")
    stellar_poll_source_id: str = Field(default="stellar")
    stellar_sync_lookback_minutes: int = Field(default=120, ge=1, le=10080)
    stellar_sync_page_size: int = Field(default=50, ge=1, le=500)
    stellar_sync_max_pages: int = Field(default=40, ge=1, le=500)
    stellar_automation_interval_seconds: int | None = Field(default=30, ge=1, le=86400)
    stellar_automation_min_interval_seconds: int = Field(default=5, ge=1, le=3600)
    stellar_automation_jira_writeback: bool = Field(default=True)
    stellar_writeback_max_issues_per_cycle: int = Field(default=100, ge=0, le=5000)
    stellar_sync_stellar_to_jira_status: bool = Field(default=True)
    stellar_sync_jira_workflow_status: bool = Field(default=True)
    stellar_sync_jira_custom_status: bool = Field(default=False)
    stellar_sync_stellar_to_jira_assignee: bool = Field(default=True)
    stellar_status_prefer_jira_workflow: bool = Field(default=True)
    stellar_jira_field_map_path: str = Field(default="config/stellar_jira_field_map.example.json")
    stellar_webhook_token: str | None = Field(default=None)
    sync_api_token: str | None = Field(default=None)

    @property
    def sync_case_id_timezone(self) -> str:
        return self.stellar_case_id_timezone

    @field_validator("sync_api_token", "stellar_webhook_token", mode="before")
    @classmethod
    def _strip_tokens(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or None

    @field_validator("stellar_api_key", "stellar_user_email", "stellar_tenant_id", mode="before")
    @classmethod
    def _strip_stellar(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or None

    @field_validator(
        "stellar_jira_project_key",
        "stellar_jira_issue_type_id",
        "stellar_jira_severity_field",
        "stellar_jira_status_field",
        "stellar_jira_alert_name_field",
        "stellar_jira_resolution_tag_field",
        "stellar_resolution_tag_map_path",
        "stellar_poll_source_id",
        "stellar_jira_field_map_path",
        "stellar_case_id_prefix",
        "stellar_case_id_jira_field",
        "stellar_default_customer_code",
        "stellar_tenants_path",
        mode="before",
    )
    @classmethod
    def _strip_stellar_jira(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        return s or None


@lru_cache
def get_stellar_settings() -> StellarSettings:
    return StellarSettings()


@lru_cache
def get_settings() -> StellarSettings:
    """Compat alias for shared notify module (Cortex fallback paths)."""
    return get_stellar_settings()


class NotifySettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    soc_notify_enabled: bool = Field(default=False)
    smtp_host: str | None = Field(default=None)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str | None = Field(default=None)
    smtp_password: str | None = Field(default=None)
    smtp_use_tls: bool = Field(default=True)
    smtp_use_ssl: bool = Field(default=False)
    smtp_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    soc_notify_from: str | None = Field(default=None)
    soc_notify_to: str | None = Field(default=None)
    soc_notify_cc: str | None = Field(default=None)
    soc_notify_subject_template: str = Field(default="{severity}{event_name}-{case_id}")
    resend_api_key: str | None = Field(default=None)

    @property
    def use_resend_api(self) -> bool:
        return bool((self.resend_api_key or "").strip())

    @property
    def is_configured(self) -> bool:
        if not (self.soc_notify_from or "").strip():
            return False
        if self.use_resend_api:
            return True
        return bool((self.smtp_host or "").strip())

    @field_validator(
        "smtp_host",
        "smtp_user",
        "smtp_password",
        "resend_api_key",
        "soc_notify_from",
        "soc_notify_to",
        "soc_notify_cc",
        mode="before",
    )
    @classmethod
    def _strip_notify(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or None


@lru_cache
def get_notify_settings() -> NotifySettings:
    return NotifySettings()
