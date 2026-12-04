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

_SERVE_PID_FILE = LOGS_DIR / "mt5_serve.pid"
_SERVE_CMD_MARKER = "pa_mt5_bridge.py"


def _serve_script() -> Path:
    return PROJECT_ROOT / "tools" / "pa_mt5_bridge.py"


def _pid_file_path() -> Path:
    return _SERVE_PID_FILE


def _write_serve_pid(pid: int) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _pid_file_path().write_text(str(pid), encoding="utf-8")
    except OSError as exc:
        logger.debug("Cannot write MT5 serve pid file: %s", exc)


def _read_serve_pid() -> int | None:
    path = _pid_file_path()
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8").strip()
        return int(raw) if raw.isdigit() else None
    except (OSError, ValueError):
        return None


def _clear_serve_pid_file() -> None:
    try:
        _pid_file_path().unlink(missing_ok=True)
    except OSError as exc:
        logger.debug("Cannot remove MT5 serve pid file: %s", exc)


def _terminate_pid(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=30,
                check=False,
            )
        else:
            os.kill(pid, 15)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("terminate pid=%s failed: %s", pid, exc)
        return False
    return True


def _list_orphan_serve_pids(*, exclude: frozenset[int] = frozenset()) -> list[int]:
    """PIDs of ``pa_mt5_bridge.py serve`` not owned by this supervisor session."""
    if sys.platform != "win32":
        return []
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        f"Where-Object {{ $_.CommandLine -like '*{_SERVE_CMD_MARKER}*' -and "
        "$_.CommandLine -match ' serve' }} | "
        "Select-Object -ExpandProperty ProcessId"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("List MT5 serve PIDs failed: %s", exc)
        return []
    out: list[int] = []
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line.isdigit():
            pid = int(line)
            if pid not in exclude and pid != os.getpid():
                out.append(pid)
    return out


def _stop_tracked_and_orphan_serves() -> None:
    """Stop child we spawned, pid-file child, and leftover serves from prior PA runs."""
    global _proc, _log_handle
    tracked = _proc
    _proc = None
    if tracked is not None and tracked.poll() is None:
        logger.info("Stopping MT5 serve subprocess pid=%s", tracked.pid)
        tracked.terminate()
        try:
            tracked.wait(timeout=15)
        except subprocess.TimeoutExpired:
            logger.warning("MT5 serve pid=%s did not exit; killing", tracked.pid)
            tracked.kill()
            tracked.wait(timeout=5)

    pid_from_file = _read_serve_pid()
    if pid_from_file is not None:
        _terminate_pid(pid_from_file)
    _clear_serve_pid_file()

    for pid in _list_orphan_serve_pids():
        logger.info("Stopping orphan MT5 serve pid=%s", pid)
        _terminate_pid(pid)

    if _log_handle is not None:
        try:
            _log_handle.close()
        except OSError:
            pass
        _log_handle = None


def is_mt5_serve_running() -> bool:
    global _proc
    return _proc is not None and _proc.poll() is None


def stop_mt5_serve() -> None:
    """Terminate PA-spawned MT5 serve (and orphans from prior runs)."""
    _stop_tracked_and_orphan_serves()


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

    # Prior PA exits (kill window, crash, repeated restarts) can leave serve orphans.
    _stop_tracked_and_orphan_serves()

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

    _write_serve_pid(_proc.pid)
    logger.info(
        "MT5 serve started pid=%s inbox=%ss positions=%ss log=%s",
        _proc.pid,
        cfg.serve_inbox_interval,
        cfg.serve_positions_interval,
        log_path,
    )
    return True
