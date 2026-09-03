"""Tests for Jira client helpers (no network)."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import JiraSettings
from app.jira.client import JiraClient, _jql_escape


class TestJqlEscape(unittest.TestCase):
    def test_escapes_quotes_and_backslashes(self) -> None:
        self.assertEqual(_jql_escape('foo"bar\\baz'), 'foo\\"bar\\\\baz')


class TestFindUserAccountIdByEmail(unittest.IsolatedAsyncioTestCase):
    async def test_exact_email_match_only(self) -> None:
        j = JiraSettings.model_construct(
            jira_base_url="https://example.atlassian.net",
            jira_user_email="u@example.com",
            jira_api_token="token",
        )
        client = JiraClient(j)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {"accountId": "wrong-id", "emailAddress": "other@example.com"},
            {"accountId": "right-id", "emailAddress": "target@example.com"},
        ]
        with patch.object(client, "_client") as mock_client_factory:
            mock_http = MagicMock()
            mock_http.get = AsyncMock(return_value=mock_response)
            mock_client_factory.return_value = mock_http
            result = await client.find_user_account_id_by_email("target@example.com")
        self.assertEqual(result, "right-id")

    async def test_no_exact_match_returns_none(self) -> None:
        j = JiraSettings.model_construct(
            jira_base_url="https://example.atlassian.net",
            jira_user_email="u@example.com",
            jira_api_token="token",
        )
        client = JiraClient(j)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {"accountId": "only-id", "emailAddress": "other@example.com"},
        ]
        with patch.object(client, "_client") as mock_client_factory:
            mock_http = MagicMock()
            mock_http.get = AsyncMock(return_value=mock_response)
            mock_client_factory.return_value = mock_http
            result = await client.find_user_account_id_by_email("target@example.com")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
