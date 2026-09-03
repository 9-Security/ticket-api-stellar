"""One Cortex XDR tenant (connection + stable id for state and Jira)."""

from __future__ import annotations

import re

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator

from app.config import CortexAuthType, Settings

_SOURCE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
_CUSTOMER_CODE_RE = re.compile(r"^[A-Za-z0-9]{2,16}$")


class CortexSource(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    source_id: str = Field(..., description="Stable id for SQLite + logs; must be unique per deployment")
    customer_code: str = Field(
        ...,
        min_length=2,
        max_length=16,
        description="Client code in middleware case ID (e.g. JJ → XSOC-JJ-260623-001)",
    )
    base_url: AnyHttpUrl
    api_key_id: str = Field(..., min_length=1)
    api_key: str = Field(..., min_length=1)
    auth_type: CortexAuthType = CortexAuthType.standard
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=600.0)
    notify_emails: str | None = Field(
        default=None,
        description="Optional extra SOC notify recipients for this tenant (comma-separated); merged with SOC_NOTIFY_TO",
    )

    @field_validator("customer_code")
    @classmethod
    def _customer_code_shape(cls, v: str) -> str:
        s = v.strip().upper()
        if not _CUSTOMER_CODE_RE.fullmatch(s):
            raise ValueError(
                "customer_code must be 2–16 alphanumeric characters (e.g. JJ for XSOC-JJ-260623-001)"
            )
        return s

    @field_validator("source_id")
    @classmethod
    def _source_id_shape(cls, v: str) -> str:
        s = v.strip()
        if not _SOURCE_ID_RE.fullmatch(s):
            raise ValueError(
                "source_id must be 1–64 chars, start with alphanumeric, "
                "and contain only letters, digits, underscore, hyphen"
            )
        return s

    @field_validator("api_key_id", "api_key", mode="before")
    @classmethod
    def _strip_secrets(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        s = v.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1].strip()
        return s

    def effective_timeout_seconds(self, settings: Settings) -> float:
        if self.timeout_seconds is not None:
            return float(self.timeout_seconds)
        return float(settings.cortex_timeout_seconds)

    @classmethod
    def from_legacy_settings(cls, settings: Settings, *, source_id: str) -> CortexSource:
        if settings.cortex_base_url is None or not settings.cortex_api_key_id or not settings.cortex_api_key:
            raise ValueError("Legacy CORTEX_BASE_URL / CORTEX_API_KEY_ID / CORTEX_API_KEY are required when no sources file")
        cc = (settings.cortex_customer_code or "").strip().upper()
        if not cc:
            raise ValueError(
                "Set CORTEX_CUSTOMER_CODE in .env for legacy single-tenant mode "
                "(or use config/cortex_sources.json with customer_code per source)"
            )
        return cls(
            source_id=source_id,
            customer_code=cc,
            base_url=settings.cortex_base_url,
            api_key_id=settings.cortex_api_key_id,
            api_key=settings.cortex_api_key,
            auth_type=settings.cortex_auth_type,
            timeout_seconds=None,
        )
