"""Tests for API token authentication."""

from __future__ import annotations

import unittest

from fastapi import HTTPException

from app.config import Settings
from app.routers.auth import require_api_token


class TestRequireApiToken(unittest.TestCase):
    def test_no_token_configured_allows_any(self) -> None:
        settings = Settings.model_construct(sync_api_token=None)
        require_api_token(settings, None)
        require_api_token(settings, "anything")

    def test_missing_header_rejected(self) -> None:
        settings = Settings.model_construct(sync_api_token="secret")
        with self.assertRaises(HTTPException) as ctx:
            require_api_token(settings, None)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_wrong_token_rejected(self) -> None:
        settings = Settings.model_construct(sync_api_token="secret")
        with self.assertRaises(HTTPException):
            require_api_token(settings, "wrong")

    def test_correct_token_accepted(self) -> None:
        settings = Settings.model_construct(sync_api_token="secret")
        require_api_token(settings, "secret")


if __name__ == "__main__":
    unittest.main()
