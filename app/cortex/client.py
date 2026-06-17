"""Async HTTP client for Cortex XDR public_api v1."""

from __future__ import annotations

from typing import Any

import httpx

from app.cortex.auth_headers import cortex_auth_headers
from app.cortex import filters as F
from app.cortex.source_model import CortexSource


class CortexAPIError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class CortexClient:
    def __init__(self, source: CortexSource, *, timeout_seconds: float) -> None:
        self._source = source
        base = str(source.base_url).rstrip("/")
        self._api_root = f"{base}/public_api/v1"
        self._timeout = httpx.Timeout(timeout_seconds)
        self._http: httpx.AsyncClient | None = None

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def __aenter__(self) -> CortexClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    def _headers(self) -> dict[str, str]:
        return cortex_auth_headers(
            api_key_id=self._source.api_key_id,
            api_key=self._source.api_key,
            auth_type=self._source.auth_type,
        )

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self._timeout)
        return self._http

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._api_root}/{path.lstrip('/')}"
        response = await self._client().post(url, headers=self._headers(), json=body)
        if response.status_code >= 400:
            msg = f"Cortex HTTP {response.status_code} for {path}"
            if response.status_code == 401:
                msg += (
                    " (unauthorized). Verify: (1) CORTEX_API_KEY_ID is the key's ID from the API Keys table "
                    "and matches this secret; (2) CORTEX_API_KEY is the complete secret, no missing characters; "
                    "(3) if the key type in Cortex is Advanced, set CORTEX_AUTH_TYPE=advanced "
                    "(Standard keys use CORTEX_AUTH_TYPE=standard or omit)."
                )
            raise CortexAPIError(
                msg,
                status_code=response.status_code,
                body=_safe_json(response),
            )
        data = response.json()
        _raise_if_api_errors(data, path=path)
        return data

    async def get_incidents(
        self,
        *,
        modification_time_ms: int | None = None,
        after_modification: bool = False,
        modification_time_from_ms: int | None = None,
        modification_time_to_ms: int | None = None,
        creation_time_from_ms: int | None = None,
        creation_time_to_ms: int | None = None,
        creation_time_ms: int | None = None,
        after_creation: bool = False,
        incident_id_list: list[str] | None = None,
        description: str | None = None,
        description_contains: bool = False,
        alert_sources: list[str] | None = None,
        status: str | None = None,
        status_equal: bool = True,
        search_from: int | None = 0,
        search_to: int | None = 100,
    ) -> dict[str, Any]:
        flt: list[dict[str, Any]] = []
        if modification_time_from_ms is not None:
            flt.append(F.filter_gte_lte("modification_time", modification_time_from_ms, gte=True))
        if modification_time_to_ms is not None:
            flt.append(F.filter_gte_lte("modification_time", modification_time_to_ms, gte=False))
        if (
            modification_time_from_ms is None
            and modification_time_to_ms is None
            and modification_time_ms is not None
        ):
            flt.append(F.filter_gte_lte("modification_time", modification_time_ms, gte=after_modification))
        if creation_time_from_ms is not None:
            flt.append(F.filter_gte_lte("creation_time", creation_time_from_ms, gte=True))
        if creation_time_to_ms is not None:
            flt.append(F.filter_gte_lte("creation_time", creation_time_to_ms, gte=False))
        if (
            creation_time_from_ms is None
            and creation_time_to_ms is None
            and creation_time_ms is not None
        ):
            flt.append(F.filter_gte_lte("creation_time", creation_time_ms, gte=after_creation))
        if incident_id_list is not None:
            flt.append(F.filter_item("incident_id_list", "in", incident_id_list))
        if description is not None:
            flt.append(F.filter_in_contains("description", description, contains=description_contains))
        if alert_sources is not None:
            flt.append(F.filter_item("alert_sources", "in", alert_sources))
        if status is not None:
            flt.append(F.filter_eq_neq("status", status, equal=status_equal))

        body = F.build_request_data(
            filters=flt or None,
            search_from=search_from,
            search_to=search_to,
        )
        return await self._post("incidents/get_incidents", body)

    async def get_incident_extra_data(
        self,
        incident_id: str,
        *,
        alerts_limit: int = 1000,
    ) -> dict[str, Any]:
        body = F.build_request_data(extra={"incident_id": incident_id, "alerts_limit": alerts_limit})
        return await self._post("incidents/get_incident_extra_data", body)

    async def get_alerts_multi_events(
        self,
        *,
        alert_id_list: list[int] | None = None,
        alert_source_list: list[str] | None = None,
        severities: list[str] | None = None,
        creation_time_ms: int | None = None,
        after_creation: bool = False,
        server_creation_time_ms: int | None = None,
        after_server_creation: bool = False,
        search_from: int | None = None,
        search_to: int | None = None,
    ) -> dict[str, Any]:
        flt: list[dict[str, Any]] = []
        if alert_id_list is not None:
            flt.append(F.filter_item("alert_id_list", "in", alert_id_list))
        if alert_source_list is not None:
            flt.append(F.filter_item("alert_source", "in", alert_source_list))
        if severities:
            flt.append(F.filter_item("severity", "in", severities))
        if creation_time_ms is not None:
            flt.append(F.filter_gte_lte("creation_time", creation_time_ms, gte=after_creation))
        if server_creation_time_ms is not None:
            flt.append(
                F.filter_gte_lte("server_creation_time", server_creation_time_ms, gte=after_server_creation)
            )
        body = F.build_request_data(
            filters=flt or None,
            search_from=search_from,
            search_to=search_to,
        )
        return await self._post("alerts/get_alerts_multi_events", body)

    async def search_issues(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST ``issue/search`` (Issues / 原始告警)."""
        return await self._post("issue/search", body)

    async def search_cases(self, body: dict[str, Any]) -> dict[str, Any]:
        """POST ``case/search`` (Cases / 聚合事件)."""
        return await self._post("case/search", body)


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _raise_if_api_errors(data: dict[str, Any], *, path: str) -> None:
    if not isinstance(data, dict):
        return
    if data.get("errors"):
        raise CortexAPIError(f"Cortex API errors for {path}", body=data.get("errors"))
    err = data.get("err_code")
    if err not in (None, 0, "0"):
        raise CortexAPIError(f"Cortex err_code={err!r} for {path}", body=data)
