"""Minimal Darktrace REST client."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx

from darktrace_report.auth import build_auth


class DarktraceAPIError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class DarktraceClient:
    def __init__(
        self,
        *,
        base_url: str,
        public_token: str,
        private_token: str,
        timeout_seconds: float = 120.0,
        verify_tls: bool = True,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._public = public_token
        self._private = private_token
        self._timeout = httpx.Timeout(timeout_seconds)
        self._verify = verify_tls
        self._http: httpx.Client | None = None

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None

    def __enter__(self) -> DarktraceClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(timeout=self._timeout, verify=self._verify)
        return self._http

    def get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        path = path if path.startswith("/") else f"/{path}"
        headers, sorted_params = build_auth(
            public_token=self._public,
            private_token=self._private,
            request_path=path,
            params=params,
        )
        url = f"{self._base}{path}"
        if sorted_params:
            url = f"{url}?{urlencode(sorted_params)}"
        response = self._client().get(url, headers=headers)
        if response.status_code >= 400:
            body: Any
            try:
                body = response.json()
            except ValueError:
                body = response.text[:2000]
            raise DarktraceAPIError(
                f"Darktrace HTTP {response.status_code} GET {path}",
                status_code=response.status_code,
                body=body,
            )
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise DarktraceAPIError("Invalid JSON from Darktrace", status_code=response.status_code) from exc
