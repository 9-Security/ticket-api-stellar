"""Read-only snapshot of Cortex→Jira sync state (SQLite meta + counts)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.cortex.sources import load_cortex_sources
from app.sync.state import SyncState

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _meta_int(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        return None


def _meta_bool(raw: str | None) -> bool | None:
    if raw is None:
        return None
    return raw == "1"


def build_cortex_jira_sync_status(settings: Settings) -> dict[str, Any]:
    state_path = _REPO_ROOT / settings.sync_state_db
    state = SyncState(state_path)
    state.init(legacy_source_id=settings.cortex_default_source_id)
    sources = load_cortex_sources(settings, _REPO_ROOT)
    by_sid: list[dict[str, Any]] = []
    for src in sources:
        sid = src.source_id
        sfx = f":{sid}"
        by_sid.append(
            {
                "source_id": sid,
                "watermark_modification_time_ms": _meta_int(state.get_meta(f"last_max_mod_ms{sfx}")),
                "last_sync_finished_at": state.get_meta(f"last_sync_finished_at{sfx}"),
                "last_sync_dry_run": _meta_bool(state.get_meta(f"last_sync_dry_run{sfx}")),
                "last_sync_fetched": _meta_int(state.get_meta(f"last_sync_fetched{sfx}")),
                "last_sync_created_count": _meta_int(state.get_meta(f"last_sync_created_count{sfx}")),
                "last_sync_would_create_count": _meta_int(state.get_meta(f"last_sync_would_create_count{sfx}")),
                "last_sync_skipped": _meta_int(state.get_meta(f"last_sync_skipped{sfx}")),
                "last_sync_ok": _meta_bool(state.get_meta(f"last_sync_ok{sfx}")),
                "linked_incidents": state.linked_incident_count(source_id=sid),
            }
        )

    wm0 = state.get_meta(f"last_max_mod_ms:{sources[0].source_id}") if sources else None
    return {
        "state_db": str(settings.sync_state_db),
        "cortex_source_count": len(sources),
        "cortex_sources": by_sid,
        "watermark_modification_time_ms": _meta_int(wm0) if len(sources) == 1 else None,
        "last_sync_finished_at": state.get_meta("last_sync_finished_at"),
        "last_sync_dry_run": _meta_bool(state.get_meta("last_sync_dry_run")),
        "last_sync_fetched": _meta_int(state.get_meta("last_sync_fetched")),
        "last_sync_created_count": _meta_int(state.get_meta("last_sync_created_count")),
        "last_sync_would_create_count": _meta_int(state.get_meta("last_sync_would_create_count")),
        "last_sync_skipped": _meta_int(state.get_meta("last_sync_skipped")),
        "last_sync_ok": _meta_bool(state.get_meta("last_sync_ok")),
        "linked_incidents": state.linked_incident_count(),
        "linked_incidents_by_source": state.linked_incident_counts_by_source(),
    }
