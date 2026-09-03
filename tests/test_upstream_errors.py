"""Tests for upstream HTTP error sanitization."""

from __future__ import annotations

import unittest

from app.http.upstream_errors import sanitize_upstream_body, upstream_error_detail


class TestSanitizeUpstreamBody(unittest.TestCase):
    def test_redacts_secret_keys(self) -> None:
        body = {"api_key": "secret123", "message": "bad request"}
        out = sanitize_upstream_body(body)
        self.assertEqual(out["api_key"], "<redacted>")
        self.assertEqual(out["message"], "bad request")

    def test_truncates_long_strings(self) -> None:
        body = {"detail": "x" * 1000}
        out = sanitize_upstream_body(body, max_len=100)
        self.assertIsInstance(out["detail"], str)
        self.assertLessEqual(len(out["detail"]), 101)


class TestUpstreamErrorDetail(unittest.TestCase):
    def test_builds_detail_from_exception(self) -> None:
        class FakeErr(Exception):
            status_code = 502
            body = {"token": "abc", "err": "fail"}

        detail = upstream_error_detail(FakeErr("boom"))
        self.assertEqual(detail["error"], "boom")
        self.assertEqual(detail["http_status"], 502)
        self.assertEqual(detail["body"]["token"], "<redacted>")


if __name__ == "__main__":
    unittest.main()
