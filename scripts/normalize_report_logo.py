#!/usr/bin/env python3
"""One-shot: crop / de-matte logo → assets/jjnet_header_logo.png (+ optional clean master)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.report.logo import (  # noqa: E402
    DEFAULT_HEADER_LOGO,
    DEFAULT_SOURCE_LOGO,
    ensure_header_logo,
    normalize_master_logo,
)


def main() -> int:
    p = argparse.ArgumentParser(description="Normalize JJNET logo for Cortex XDR monthly Word reports.")
    p.add_argument("--source", type=Path, default=DEFAULT_SOURCE_LOGO, help="Raw logo (default: assets/jjnet_logo.png)")
    p.add_argument("--header", type=Path, default=DEFAULT_HEADER_LOGO, help="Header PNG output (default: assets/jjnet_header_logo.png)")
    p.add_argument(
        "--replace-master",
        action="store_true",
        help="Also overwrite --source with cropped true-RGBA master (removes checkerboard padding)",
    )
    p.add_argument("--force", action="store_true", help="Regenerate even if outputs are newer than source")
    args = p.parse_args()

    src = args.source.expanduser()
    if not src.is_absolute():
        src = ROOT / src

    header_out = ensure_header_logo(source=src, header=args.header, force=args.force)
    print(f"Header logo: {header_out}")

    if args.replace_master:
        master = normalize_master_logo(src, src, force=True)
        print(f"Master logo replaced: {master}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
