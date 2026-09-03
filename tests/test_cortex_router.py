"""Smoke test: Cortex router dependency closes httpx client."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.routers.cortex import resolve_cortex_client


class TestCortexClientDependency(unittest.IsolatedAsyncioTestCase):
    async def test_yields_and_closes_client(self) -> None:
        mock_client = MagicMock()
        mock_client.aclose = AsyncMock()
        mock_src = MagicMock()
        mock_src.effective_timeout_seconds.return_value = 30.0

        with (
            patch("app.routers.cortex._fresh_settings") as mock_settings,
            patch("app.routers.cortex.load_cortex_sources", return_value=[mock_src]),
            patch("app.routers.cortex.CortexClient", return_value=mock_client),
        ):
            mock_settings.return_value = MagicMock()
            gen = resolve_cortex_client(source_id=None)
            client = await gen.__anext__()
            self.assertIs(client, mock_client)
            with self.assertRaises(StopAsyncIteration):
                await gen.__anext__()
        mock_client.aclose.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
