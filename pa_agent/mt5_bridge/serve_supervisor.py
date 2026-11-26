"""Start ``tools/pa_mt5_bridge.py serve`` with PA GUI; stop on app exit."""
from __future__ import annotations

import atexit
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import TextIO

from pa_agent.config.paths import LOGS_DIR, PROJECT_ROOT
from pa_agent.config.settings import Mt5ExecutionSettings

logger = logging.getLogger(__name__)

_proc: subprocess.Popen[bytes] | subprocess.Popen[str] | None = None
_log_handle: TextIO | None = None
_atexit_registered = False


def _serve_script() -> Path:
    return PROJECT_ROOT / "tools" / "pa_mt5_bridge.py"


def is_mt5_serve_running() -> bool:
    global _proc
    return _proc is not None and _proc.poll() is None


def stop_mt5_serve() -> None:
    """Terminate the companion serve process if we started it."""
    global _proc, _log_handle
    proc = _proc
    _proc = None
    if proc is None:
        return
    if proc.poll() is None:
        logger.info("Stopping MT5 serve subprocess pid=%s", proc.pid)
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            logger.warning("MT5 serve pid=%s did not exit; killing", proc.pid)
            proc.kill()
            proc.wait(timeout=5)
    if _log_handle is not None:
        try:
            _log_handle.close()
        except OSError:
            pass
        _log_handle = None


def start_mt5_serve_if_configured(cfg: Mt5ExecutionSettings) -> bool:
    """Spawn serve when ``enabled`` and ``auto_start_serve_with_pa`` (unless env opt-out).

    Returns True if a new subprocess was started.
    """
    global _proc, _log_handle, _atexit_registered

    if os.environ.get("PA_MT5_NO_AUTO_SERVE", "").strip().lower() in ("1", "true", "yes"):
        logger.info("MT5 serve auto-start skipped (PA_MT5_NO_AUTO_SERVE)")
        return False
    if not cfg.enabled or not cfg.auto_start_serve_with_pa:
        return False
    if is_mt5_serve_running():
        return False

    script = _serve_script()
    if not script.is_file():
        logger.error("MT5 serve script missing: %s", script)
        return False

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / "mt5_serve.log"
    try:
        _log_handle = open(log_path, "a", encoding="utf-8", buffering=1)
    except OSError as exc:
        logger.error("Cannot open MT5 serve log %s: %s", log_path, exc)
        return False

    cmd = [
        sys.executable,
        str(script),
        "serve",
        "--inbox-interval",
        str(cfg.serve_inbox_interval),
        "--positions-interval",
        str(cfg.serve_positions_interval),
    ]
    kwargs: dict = {
        "cwd": str(PROJECT_ROOT),
        "stdout": _log_handle,
        "stderr": subprocess.STDOUT,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    try:
        _proc = subprocess.Popen(cmd, **kwargs)
    except OSError as exc:
        logger.error("Failed to start MT5 serve: %s", exc)
        try:
            _log_handle.close()
        except OSError:
            pass
        _log_handle = None
        _proc = None
        return False

    if not _atexit_registered:
        atexit.register(stop_mt5_serve)
        _atexit_registered = True

    logger.info(
        "MT5 serve started pid=%s inbox=%ss positions=%ss log=%s",
        _proc.pid,
        cfg.serve_inbox_interval,
        cfg.serve_positions_interval,
        log_path,
    )
    return True
