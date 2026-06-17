"""Repeatable Cortex→Jira sync: logging, graceful shutdown, optional fixed interval."""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import time
from typing import Any

from app.sync.runner import run_cortex_to_jira_sync

logger = logging.getLogger("ticket_api.automation")

_ERR_BODY_LOG_MAX = 4000


def _log_sync_errors(errors: Any) -> None:
    if not isinstance(errors, list) or not errors:
        return
    for raw in errors:
        if not isinstance(raw, dict):
            logger.warning("sync error (non-dict): %s", raw)
            continue
        msg = raw.get("error") or raw.get("detail") or raw.get("scope") or "unknown"
        logger.warning(
            "sync error source_id=%s incident_id=%s http_status=%s: %s",
            raw.get("source_id"),
            raw.get("incident_id"),
            raw.get("http_status"),
            msg,
        )
        body = raw.get("body")
        if body is not None:
            try:
                text = json.dumps(body, default=str)
            except TypeError:
                text = str(body)
            if len(text) > _ERR_BODY_LOG_MAX:
                text = text[:_ERR_BODY_LOG_MAX] + "…(truncated)"
            logger.warning("sync error response body: %s", text)


def setup_automation_logging(*, level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    root.setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def _interruptible_sleep(seconds: float, stop: asyncio.Event) -> None:
    if seconds <= 0:
        return
    deadline = time.monotonic() + seconds
    while not stop.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        chunk = min(remaining, 1.0)
        try:
            await asyncio.wait_for(stop.wait(), timeout=chunk)
            return
        except asyncio.TimeoutError:
            pass


async def run_automation_service(*, interval_seconds: int | None, dry_run: bool) -> int:
    """
    Run sync cycles. If ``interval_seconds`` is None or <= 0, run one cycle and exit.
    Otherwise repeat every ``interval_seconds`` until SIGINT/SIGTERM (Unix).

    Returns a process-style exit code: 0 if every completed cycle reported ok,
    1 if any cycle completed with ok false, 2 on configuration error.
    """
    setup_automation_logging()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass

    exit_code = 0
    first = True
    while not stop.is_set():
        if not first and interval_seconds is not None and interval_seconds > 0:
            logger.info("sleeping %s s until next cycle", interval_seconds)
            await _interruptible_sleep(float(interval_seconds), stop)
            if stop.is_set():
                break
        first = False

        logger.info("sync cycle start dry_run=%s", dry_run)
        try:
            out: dict[str, Any] = await run_cortex_to_jira_sync(dry_run=dry_run)
        except ValueError as e:
            logger.error("configuration error: %s", e)
            return 2
        except Exception:
            logger.exception("sync cycle failed with an unexpected error")
            exit_code = 1
            if interval_seconds is None or interval_seconds <= 0:
                break
            continue

        if not out.get("ok"):
            exit_code = 1
        err_n = len(out.get("errors") or [])
        logger.info(
            "sync cycle done ok=%s fetched=%s created=%s would_create=%s skipped=%s errors=%s",
            out.get("ok"),
            out.get("fetched"),
            len(out.get("created") or []),
            len(out.get("would_create") or []),
            out.get("skipped_already_synced"),
            err_n,
        )
        if err_n:
            _log_sync_errors(out.get("errors"))

        if interval_seconds is None or interval_seconds <= 0:
            break

    if stop.is_set():
        logger.info("shutdown signal received, exiting")
        return 0
    return exit_code
