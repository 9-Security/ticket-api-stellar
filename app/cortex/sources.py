"""Load one or many Cortex XDR sources from config/cortex_sources.json or legacy .env."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import Settings
from app.cortex.source_model import CortexSource

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def sources_file_nonempty(repo_root: Path, relative_path: str) -> bool:
    path = repo_root / relative_path
    if not path.is_file():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(raw, list) and len(raw) > 0


def _expand_env_strings(obj: Any) -> Any:
    if isinstance(obj, str):

        def repl(m: re.Match[str]) -> str:
            name = m.group(1)
            v = os.environ.get(name)
            if v is None:
                raise ValueError(f"Environment variable {name!r} is not set (referenced in cortex_sources.json)")
            return v

        return _ENV_REF.sub(repl, obj)
    if isinstance(obj, dict):
        return {str(k): _expand_env_strings(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand_env_strings(x) for x in obj]
    return obj


def load_cortex_sources(settings: Settings, repo_root: Path) -> list[CortexSource]:
    path = repo_root / settings.cortex_sources_path
    if not sources_file_nonempty(repo_root, settings.cortex_sources_path):
        return [CortexSource.from_legacy_settings(settings, source_id=settings.cortex_default_source_id)]

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        return [CortexSource.from_legacy_settings(settings, source_id=settings.cortex_default_source_id)]
    expanded = _expand_env_strings(raw)
    out: list[CortexSource] = []
    seen: set[str] = set()
    for i, item in enumerate(expanded):
        if not isinstance(item, dict):
            raise ValueError(f"cortex_sources.json: entry {i} must be an object")
        try:
            src = CortexSource.model_validate(item)
        except ValidationError as e:
            raise ValueError(f"cortex_sources.json entry {i}: {e}") from e
        if src.source_id in seen:
            raise ValueError(f"Duplicate source_id in cortex_sources.json: {src.source_id!r}")
        seen.add(src.source_id)
        out.append(src)
    return out


def get_source_by_id(sources: list[CortexSource], source_id: str) -> CortexSource | None:
    for s in sources:
        if s.source_id == source_id:
            return s
    return None
