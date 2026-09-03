"""Tests for SQLite sync state (claims, pending, case sequences)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.sync.state import PENDING_JIRA_KEY, SyncState


class TestSyncState(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.state = SyncState(Path(self._tmpdir.name) / "test.sqlite")
        self.state.init(legacy_source_id="default")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_try_claim_and_record(self) -> None:
        self.assertEqual(self.state.try_claim("src1", "inc-1"), "claimed")
        self.assertEqual(self.state.try_claim("src1", "inc-1"), "pending")
        self.state.record("src1", "inc-1", "XSOC-1")
        self.assertEqual(self.state.try_claim("src1", "inc-1"), "synced")
        self.assertTrue(self.state.has_incident("src1", "inc-1"))

    def test_release_claim_clears_pending(self) -> None:
        self.assertEqual(self.state.try_claim("src1", "inc-2"), "claimed")
        self.state.release_claim("src1", "inc-2")
        self.assertEqual(self.state.try_claim("src1", "inc-2"), "claimed")

    def test_pending_not_counted_as_synced(self) -> None:
        self.state.try_claim("src1", "inc-3")
        self.assertFalse(self.state.has_incident("src1", "inc-3"))
        self.assertEqual(self.state.get_jira_key("src1", "inc-3"), PENDING_JIRA_KEY)

    def test_case_sequence_increments(self) -> None:
        self.assertEqual(self.state.increment_case_sequence("JJ", "260624"), 1)
        self.assertEqual(self.state.increment_case_sequence("JJ", "260624"), 2)
        self.assertEqual(self.state.increment_case_sequence("AB", "260624"), 1)

    def test_lookup_incident_by_jira_key(self) -> None:
        self.state.record("stellar", "abc123", "AIXSOC-42")
        self.assertEqual(
            self.state.lookup_incident_by_jira_key("AIXSOC-42", source_id="stellar"),
            "abc123",
        )
        self.assertIsNone(
            self.state.lookup_incident_by_jira_key(PENDING_JIRA_KEY, source_id="stellar"),
        )


if __name__ == "__main__":
    unittest.main()
