"""JWT access token from Stellar Cyber API key (refresh token)."""

from __future__ import annotations

import httpx


async def fetch_access_token(
    *,
    base_url: str,
    api_key: str,
    timeout_seconds: float,
    verify_tls: bool,
) -> str:
    """
    Exchange API key for a short-lived JWT.

    See https://docs.stellarcyber.ai/5.5.x/Using/API/API-Auth.htm
    POST https://{host}/connect/api/v1/access_token
    Header: Authorization: Bearer {api_key}
    """
    host = base_url.rstrip("/")
    url = f"{host}/connect/api/v1/access_token"
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds), verify=verify_tls) as client:
        response = await client.post(url, headers={"Authorization": f"Bearer {api_key}"})
    if response.status_code >= 400:
        raise RuntimeError(
            f"Stellar access_token HTTP {response.status_code}: {response.text[:500]}"
        )
    try:
        payload = response.json()
    except ValueError as e:
        raise RuntimeError("Stellar access_token: invalid JSON response") from e
    token = payload.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise RuntimeError("Stellar access_token: missing access_token in response")
    return token.strip()
