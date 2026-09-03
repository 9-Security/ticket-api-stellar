from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import AnyHttpUrl, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root (parent of app/), so .env loads correctly regardless of cwd.
_REPO_ROOT = Path(__file__).resolve().parent.parent


class CortexAuthType(str, Enum):
    standard = "standard"
    advanced = "advanced"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    cortex_base_url: AnyHttpUrl | None = Field(
        default=None,
        description="Tenant API host when not using config/cortex_sources.json",
    )
    cortex_api_key_id: str | None = Field(default=None)
    cortex_api_key: str | None = Field(default=None)
    cortex_auth_type: CortexAuthType = CortexAuthType.standard
    cortex_timeout_seconds: float = 60.0
    cortex_sources_path: str = Field(
        default="config/cortex_sources.json",
        description="Relative to repo root; if non-empty JSON array exists, it defines all Cortex tenants",
    )
    cortex_default_source_id: str = Field(
        default="default",
        description="source_id for legacy single-tenant .env and SQLite migration of old rows",
    )
    cortex_customer_code: str | None = Field(
        default=None,
        description="Legacy single-tenant client code for case IDs (e.g. JJ); multi-tenant uses cortex_sources.json",
    )

    sync_state_db: str = Field(default="data/sync_state.sqlite", description="Relative to repo root")
    sync_field_map_path: str = Field(
        default="config/cortex_jira_field_map.json",
        description="Relative to repo root; optional for custom fields",
    )
    sync_lookback_minutes: int = Field(default=120, ge=1, le=10080)
    sync_page_size: int = Field(default=50, ge=1, le=500)
    sync_max_pages: int = Field(
        default=40,
        ge=1,
        le=500,
        description="Max Cortex incident pages per poll cycle (page_size × max_pages cap per source)",
    )
    sync_enrich_concurrency: int = Field(
        default=5,
        ge=1,
        le=50,
        description="Max concurrent get_incident_extra_data calls per sync cycle",
    )
    sync_summary_template: str = Field(
        default="[{severity}][{event_name}][{customer_code}]",
        description="Python format() keys: incident JSON + customer_code / 客戶代號 (from source); event_name needs extra_data enrich",
    )
    sync_case_id_prefix: str = Field(
        default="XSOC",
        description="Fixed prefix for middleware 案件編號 (e.g. XSOC-JJ-260623-001)",
    )
    sync_case_id_timezone: str = Field(
        default="Asia/Taipei",
        description="IANA timezone for case ID date segment (yymmdd)",
    )
    sync_case_id_jira_field: str = Field(
        default="customfield_10060",
        description="Jira field id for middleware-generated 案件編號",
    )
    sync_api_token: str | None = Field(
        default=None,
        description="If set, POST /v1/sync/cortex-to-jira requires header X-Sync-Token",
    )
    sync_automation_interval_seconds: int | None = Field(
        default=None,
        ge=1,
        le=86400,
        description="When set, automation runs continuously with this sleep between cycles unless --interval overrides",
    )
    sync_automation_min_interval_seconds: int = Field(
        default=5,
        ge=1,
        le=3600,
        description="Minimum allowed --interval / SYNC_AUTOMATION_INTERVAL_SECONDS (rate-limit guardrail)",
    )
    sync_fetch_alert_actions: bool = Field(
        default=True,
        description="Call get_incident_extra_data per new incident to map alert Action → Jira 遏制行動",
    )
    sync_fetch_event_name: bool = Field(
        default=True,
        description="Call get_incident_extra_data per new incident for primary alert name → Jira 告警名稱",
    )
    sync_alert_actions_limit: int = Field(
        default=100,
        ge=1,
        le=1000,
        description="alerts_limit for get_incident_extra_data when enriching from alerts",
    )

    @field_validator("cortex_auth_type", mode="before")
    @classmethod
    def _normalize_auth_type(cls, v: object) -> object:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("cortex_api_key_id", "cortex_api_key", mode="before")
    @classmethod
    def _strip_cortex_secrets(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        if not s:
            return None
        return s

    @field_validator("cortex_customer_code", mode="before")
    @classmethod
    def _strip_customer_code(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip().upper()
        return s if s else None

    @field_validator("sync_case_id_prefix", mode="before")
    @classmethod
    def _strip_case_prefix(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        s = v.strip().upper()
        return s if s else "XSOC"

    @field_validator("cortex_default_source_id", mode="before")
    @classmethod
    def _strip_default_source(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or "default"

    @model_validator(mode="after")
    def _cortex_legacy_or_sources_file(self) -> Self:
        from app.cortex.sources import sources_file_nonempty

        if sources_file_nonempty(_REPO_ROOT, self.cortex_sources_path):
            return self
        if self.cortex_base_url and self.cortex_api_key_id and self.cortex_api_key:
            return self
        raise ValueError(
            "Cortex: set CORTEX_BASE_URL, CORTEX_API_KEY_ID, and CORTEX_API_KEY for a single tenant, "
            f"or add a non-empty JSON array to {_REPO_ROOT / self.cortex_sources_path} "
            "(see config/cortex_sources.example.json)."
        )

    @field_validator("sync_api_token", mode="before")
    @classmethod
    def _strip_sync_token(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        if not s:
            return None
        return s


@lru_cache
def get_settings() -> Settings:
    return Settings()


class JiraSettings(BaseSettings):
    """Jira-only env (does not require Cortex vars). Used by verify script and future Jira client."""

    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    jira_base_url: AnyHttpUrl | None = Field(default=None)
    jira_user_email: str | None = Field(default=None)
    jira_api_token: str | None = Field(default=None)
    jira_project_key: str | None = Field(default=None, description="e.g. XSOC — used by field-map verify")
    jira_issue_type_name: str | None = Field(
        default=None,
        description='e.g. "[System] Incident" — used when JIRA_ISSUE_TYPE_ID is unset',
    )
    jira_issue_type_id: str | None = Field(
        default=None,
        description="Numeric id from GET /rest/api/3/project/{key} issueTypes[].id; avoids issuetype name mismatch in REST",
    )
    jira_request_type_field: str = Field(
        default="customfield_10010",
        description="JSM Request Type field id (portalKey/requestTypeKey string value)",
    )
    jira_request_type_value: str | None = Field(
        default=None,
        description="Optional override e.g. xsoc/<uuid> for 威脅告警/XDR; auto-resolved if JIRA_SERVICE_DESK_ID set",
    )
    jira_service_desk_id: str | None = Field(
        default=None,
        description="Service desk id (e.g. 2 for XSOC) to resolve Request Type from issue type id",
    )

    @field_validator("jira_user_email", "jira_api_token", mode="before")
    @classmethod
    def _strip_jira_only(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        if not s:
            return None
        return s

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
        if not s:
            return None
        return s


@lru_cache
def get_jira_settings() -> JiraSettings:
    return JiraSettings()


class StellarSettings(BaseSettings):
    """Stellar Cyber-only env (parallel SOC line; does not require Cortex vars)."""

    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    stellar_base_url: AnyHttpUrl | None = Field(
        default=None,
        description="DP host only, e.g. https://poc-apac.stellarcyber.cloud (no /connect path)",
    )
    stellar_api_key: str | None = Field(
        default=None,
        description="API key from System | Users | API Keys (used as Bearer refresh token for JWT)",
    )
    stellar_user_email: str | None = Field(
        default=None,
        description="Optional; API service account email (logging / docs only for query script)",
    )
    stellar_tenant_id: str | None = Field(
        default=None,
        description="Optional tenant_id query filter for GET /cases",
    )
    stellar_timeout_seconds: float = 60.0
    stellar_http_max_retries: int = Field(
        default=1,
        ge=0,
        le=5,
        description="Retry idempotent Stellar GET requests on timeout/5xx (0=off)",
    )
    stellar_tls_verify: bool = Field(
        default=True,
        description="Set false only if POC TLS chain fails (lab); prefer fixing CA trust",
    )
    stellar_jira_project_key: str = Field(
        default="AIXSOC",
        description="Jira project for Stellar→Jira tickets (parallel to JIRA_PROJECT_KEY / XSOC)",
    )
    stellar_jira_issue_type_id: str = Field(
        default="10092",
        description='Jira issue type id in stellar_jira_project_key (e.g. 威脅告警/AIxSOC)',
    )
    stellar_jira_severity_field: str = Field(
        default="customfield_10057",
        description="Jira field id for 嚴重程度 (single-select); Stellar severity → {\"value\": ...}",
    )
    stellar_jira_status_field: str = Field(
        default="customfield_10061",
        description="Jira 事件狀態; Stellar status → {\"value\": ...}",
    )
    stellar_jira_alert_name_field: str = Field(
        default="customfield_10122",
        description="Jira 告警名稱 (ADF); Stellar case name",
    )
    stellar_jira_resolution_tag_field: str | None = Field(
        default="customfield_10201",
        description="Jira resolution tag (option); maps to Stellar tags via config/stellar_resolution_tag_map.json",
    )
    stellar_resolution_tag_map_path: str = Field(
        default="config/stellar_resolution_tag_map.json",
        description="Jira resolution tag ↔ Stellar tags pairs",
    )
    stellar_sync_state_db: str = Field(
        default="data/stellar_sync_state.sqlite",
        description="SQLite for Stellar case_id sequences (separate from Cortex sync_state)",
    )
    stellar_case_id_prefix: str = Field(
        default="XSOC",
        description="案件編號 prefix; same pattern as SYNC_CASE_ID_PREFIX (XSOC-{客戶代號}-date-seq)",
    )
    stellar_case_id_timezone: str = Field(
        default="Asia/Taipei",
        description="Timezone for 案件編號 date segment",
    )
    stellar_case_id_jira_field: str = Field(
        default="customfield_10060",
        description="Jira 案件編號 field id",
    )
    stellar_summary_template: str = Field(
        default="[{severity}][{event_name}][{customer_code}]",
        description="Jira summary; keys: severity, event_name (primary alert), customer_code (from tenant_name)",
    )
    stellar_default_customer_code: str | None = Field(
        default=None,
        description="Fallback 客戶代號 when case has no tenant_name",
    )
    stellar_tenants_path: str = Field(
        default="config/stellar_tenants.json",
        description="Multi-tenant report config (copy from config/stellar_tenants.example.json)",
    )
    stellar_poll_source_id: str = Field(
        default="stellar",
        description="Logical source_id in stellar_sync_state.sqlite (incident_jira table)",
    )
    stellar_sync_lookback_minutes: int = Field(default=120, ge=1, le=10080)
    stellar_sync_page_size: int = Field(default=50, ge=1, le=500)
    stellar_sync_max_pages: int = Field(
        default=40,
        ge=1,
        le=500,
        description="Max Stellar case pages per poll cycle",
    )
    stellar_automation_interval_seconds: int | None = Field(
        default=30,
        ge=1,
        le=86400,
        description="stellar-automation loop interval (seconds); CLI --interval overrides",
    )
    stellar_automation_min_interval_seconds: int = Field(default=5, ge=1, le=3600)
    stellar_automation_jira_writeback: bool = Field(
        default=True,
        description="Each automation cycle also syncs Jira→Stellar fields for linked AIxSOC tickets",
    )
    stellar_writeback_max_issues_per_cycle: int = Field(
        default=100,
        ge=0,
        le=5000,
        description="Max linked Jira keys per write-back cycle (0 = no limit)",
    )
    stellar_sync_stellar_to_jira_status: bool = Field(
        default=True,
        description="On poll, push Stellar status changes to linked Jira tickets",
    )
    stellar_sync_jira_workflow_status: bool = Field(
        default=True,
        description="Sync Jira workflow Ticket Status (transitions) with Stellar status",
    )
    stellar_sync_jira_custom_status: bool = Field(
        default=False,
        description="Deprecated for status sync: use Ticket Status only (STELLAR_SYNC_JIRA_WORKFLOW_STATUS)",
    )
    stellar_sync_stellar_to_jira_assignee: bool = Field(
        default=True,
        description="On poll, push Stellar assignee email → Jira Ticket Assignee",
    )
    stellar_status_prefer_jira_workflow: bool = Field(
        default=True,
        description="Unused: status sync always uses Jira Ticket Status (workflow)",
    )
    stellar_jira_field_map_path: str = Field(
        default="config/stellar_jira_field_map.example.json",
        description="Jira customfield ids for Stellar write-back (severity, status, …)",
    )
    stellar_webhook_token: str | None = Field(
        default=None,
        description="If set, POST /v1/webhooks/jira-stellar requires X-Stellar-Webhook-Token "
        "(falls back to SYNC_API_TOKEN when unset)",
    )
    sync_api_token: str | None = Field(
        default=None,
        description="Optional HTTP API token (X-Sync-Token / X-Stellar-Webhook-Token fallback); "
        "used by Stellar-only deployments without Cortex Settings",
    )

    @field_validator("sync_api_token", mode="before")
    @classmethod
    def _strip_stellar_sync_token(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s or None

    @field_validator("stellar_webhook_token", mode="before")
    @classmethod
    def _strip_stellar_webhook_token(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        return s or None

    @field_validator("stellar_api_key", "stellar_user_email", "stellar_tenant_id", mode="before")
    @classmethod
    def _strip_stellar(cls, v: object) -> object:
        if v is None or not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        if not s:
            return None
        return s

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
        if not s:
            return None
        return s


@lru_cache
def get_stellar_settings() -> StellarSettings:
    return StellarSettings()


class NotifySettings(BaseSettings):
    """SMTP email notifications to SOC when new Jira tickets are created."""

    model_config = SettingsConfigDict(
        env_file=str(_REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        env_file_optional=True,
        extra="ignore",
    )

    soc_notify_enabled: bool = Field(
        default=False,
        description="When true, send email to SOC after each successful Jira ticket create (not dry-run)",
    )
    smtp_host: str | None = Field(default=None, description="SMTP server hostname")
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_user: str | None = Field(default=None, description="SMTP AUTH username (optional)")
    smtp_password: str | None = Field(default=None, description="SMTP AUTH password (optional)")
    smtp_use_tls: bool = Field(
        default=True,
        description="Use STARTTLS (typical for port 587)",
    )
    smtp_use_ssl: bool = Field(
        default=False,
        description="Use implicit SSL (typical for port 465); mutually exclusive with STARTTLS in practice",
    )
    smtp_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    soc_notify_from: str | None = Field(
        default=None,
        description="From address for SOC notification emails",
    )
    soc_notify_to: str | None = Field(
        default=None,
        description="Comma/semicolon-separated SOC recipient emails",
    )
    soc_notify_cc: str | None = Field(
        default=None,
        description="Optional CC recipients (comma/semicolon-separated)",
    )
    soc_notify_subject_template: str = Field(
        default="<JJNET XMDR告警> 風險等級：[{severity}] [{customer_code}] 資安事件 [{event_name}]",
        description="Email subject; keys: severity, event_name (告警名稱), case_id, customer_code, …",
    )
    resend_api_key: str | None = Field(
        default=None,
        description="Resend API key (re_…); when set, sends via Resend HTTP API by default",
    )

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
