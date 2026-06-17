"""SQLite state: which Cortex incidents already have a Jira issue (per XDR source_id)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

# Row exists but Jira create may not have finished (crash between API call and record).
PENDING_JIRA_KEY = "__pending__"

ClaimStatus = Literal["synced", "claimed", "pending"]


class SyncState:
    def __init__(self, path: Path) -> None:
        self.path = path

    def init(self, *, legacy_source_id: str = "default") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as c:
            c.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            cur = c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='incident_jira'")
            if cur.fetchone() is None:
                c.execute(
                    "CREATE TABLE incident_jira ("
                    "source_id TEXT NOT NULL, incident_id TEXT NOT NULL, "
                    "jira_key TEXT NOT NULL, synced_at TEXT NOT NULL, "
                    "PRIMARY KEY (source_id, incident_id))"
                )
                c.commit()
                return
            cols = {row[1] for row in c.execute("PRAGMA table_info(incident_jira)")}
            if "source_id" in cols:
                c.commit()
                return
            c.execute("ALTER TABLE incident_jira RENAME TO incident_jira_legacy_mig")
            c.execute(
                "CREATE TABLE incident_jira ("
                "source_id TEXT NOT NULL, incident_id TEXT NOT NULL, "
                "jira_key TEXT NOT NULL, synced_at TEXT NOT NULL, "
                "PRIMARY KEY (source_id, incident_id))"
            )
            c.execute(
                "INSERT INTO incident_jira (source_id, incident_id, jira_key, synced_at) "
                "SELECT ?, incident_id, jira_key, synced_at FROM incident_jira_legacy_mig",
                (legacy_source_id,),
            )
            c.execute("DROP TABLE incident_jira_legacy_mig")
            row = c.execute("SELECT v FROM meta WHERE k='last_max_mod_ms'").fetchone()
            if row and row[0] is not None:
                c.execute(
                    "INSERT OR REPLACE INTO meta (k,v) VALUES (?,?)",
                    (f"last_max_mod_ms:{legacy_source_id}", str(row[0])),
                )
                c.execute("DELETE FROM meta WHERE k='last_max_mod_ms'")
            c.commit()

    def has_incident(self, source_id: str, incident_id: str) -> bool:
        """True if incident is fully synced (not ``PENDING_JIRA_KEY``)."""
        key = self.get_jira_key(source_id, incident_id)
        return key is not None and key != PENDING_JIRA_KEY

    def get_jira_key(self, source_id: str, incident_id: str) -> str | None:
        with sqlite3.connect(self.path) as c:
            r = c.execute(
                "SELECT jira_key FROM incident_jira WHERE source_id=? AND incident_id=?",
                (source_id, incident_id),
            ).fetchone()
            return str(r[0]) if r and r[0] is not None else None

    def lookup_incident_by_jira_key(self, jira_key: str, *, source_id: str) -> str | None:
        """Return Stellar/Cortex incident_id for a synced Jira key, or None."""
        key = str(jira_key or "").strip()
        if not key or key == PENDING_JIRA_KEY:
            return None
        with sqlite3.connect(self.path) as c:
            r = c.execute(
                "SELECT incident_id FROM incident_jira "
                "WHERE source_id=? AND jira_key=? AND jira_key!=?",
                (source_id, key, PENDING_JIRA_KEY),
            ).fetchone()
            return str(r[0]) if r and r[0] is not None else None

    def try_claim(self, source_id: str, incident_id: str) -> ClaimStatus:
        """Reserve an incident for create: ``claimed`` (new), ``synced``, or ``pending`` (in-flight)."""
        ts = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT jira_key FROM incident_jira WHERE source_id=? AND incident_id=?",
                (source_id, incident_id),
            ).fetchone()
            if row and row[0] is not None:
                key = str(row[0])
                if key != PENDING_JIRA_KEY:
                    c.commit()
                    return "synced"
                c.commit()
                return "pending"
            c.execute(
                "INSERT INTO incident_jira (source_id, incident_id, jira_key, synced_at) "
                "VALUES (?,?,?,?)",
                (source_id, incident_id, PENDING_JIRA_KEY, ts),
            )
            c.commit()
            return "claimed"

    def release_claim(self, source_id: str, incident_id: str) -> None:
        """Drop a pending row so a failed create can be retried."""
        with sqlite3.connect(self.path) as c:
            c.execute(
                "DELETE FROM incident_jira WHERE source_id=? AND incident_id=? AND jira_key=?",
                (source_id, incident_id, PENDING_JIRA_KEY),
            )
            c.commit()

    def record(self, source_id: str, incident_id: str, jira_key: str) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as c:
            c.execute(
                "INSERT OR REPLACE INTO incident_jira (source_id, incident_id, jira_key, synced_at) "
                "VALUES (?,?,?,?)",
                (source_id, incident_id, jira_key, ts),
            )
            c.commit()

    def get_meta(self, key: str) -> str | None:
        with sqlite3.connect(self.path) as c:
            r = c.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
            return str(r[0]) if r else None

    def set_meta(self, key: str, value: str) -> None:
        with sqlite3.connect(self.path) as c:
            c.execute("INSERT OR REPLACE INTO meta (k,v) VALUES (?,?)", (key, value))
            c.commit()

    def increment_case_sequence(self, customer_code: str, date_ymd: str) -> int:
        """Atomically bump daily sequence for ``customer_code`` (1-based)."""
        from app.sync.case_id import case_seq_meta_key

        key = case_seq_meta_key(customer_code, date_ymd)
        with sqlite3.connect(self.path) as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
            n = (int(row[0]) if row and row[0] is not None else 0) + 1
            c.execute("INSERT OR REPLACE INTO meta (k,v) VALUES (?,?)", (key, str(n)))
            c.commit()
            return n

    def linked_incident_count(self, *, source_id: str | None = None) -> int:
        with sqlite3.connect(self.path) as c:
            if source_id is None:
                r = c.execute("SELECT COUNT(*) FROM incident_jira").fetchone()
            else:
                r = c.execute(
                    "SELECT COUNT(*) FROM incident_jira WHERE source_id=?",
                    (source_id,),
                ).fetchone()
            return int(r[0]) if r and r[0] is not None else 0

    def linked_incident_counts_by_source(self) -> dict[str, int]:
        with sqlite3.connect(self.path) as c:
            rows = c.execute(
                "SELECT source_id, COUNT(*) FROM incident_jira GROUP BY source_id ORDER BY source_id"
            ).fetchall()
        return {str(sid): int(n) for sid, n in rows}

    def list_linked_jira_keys(self, source_id: str) -> list[tuple[str, str]]:
        """Return ``(incident_id, jira_key)`` rows that finished sync (not pending)."""
        with sqlite3.connect(self.path) as c:
            rows = c.execute(
                "SELECT incident_id, jira_key FROM incident_jira "
                "WHERE source_id=? AND jira_key!=? ORDER BY synced_at DESC",
                (source_id, PENDING_JIRA_KEY),
            ).fetchall()
        out: list[tuple[str, str]] = []
        for iid, key in rows:
            ik = str(iid or "").strip()
            jk = str(key or "").strip()
            if ik and jk:
                out.append((ik, jk))
        return out
