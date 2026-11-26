"""Cross-process lock so PA GUI and serve never hit MetaTrader5 API at once."""
from __future__ import annotations

import contextlib
import sys
import time
from pathlib import Path

from pa_agent.config.paths import LOGS_DIR

_LOCK_PATH: Path = LOGS_DIR / ".mt5_ipc.lock"


class Mt5IpcLockTimeout(TimeoutError):
    """Another process held the MT5 lock too long."""


@contextlib.contextmanager
def mt5_ipc_lock(*, timeout_s: float = 20.0):
    """Exclusive lock for initialize / copy_rates / order_send in this terminal."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(_LOCK_PATH, "a+b")
    acquired = False
    start = time.monotonic()
    try:
        while not acquired:
            if sys.platform == "win32":
                import msvcrt

                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    acquired = True
                except OSError:
                    if time.monotonic() - start >= timeout_s:
                        raise Mt5IpcLockTimeout(
                            f"MT5 API lock timeout after {timeout_s:.0f}s "
                            "(PA 与 serve 正在轮流占用终端)"
                        ) from None
                    time.sleep(0.04)
            else:
                import fcntl

                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                except BlockingIOError:
                    if time.monotonic() - start >= timeout_s:
                        raise Mt5IpcLockTimeout(
                            f"MT5 API lock timeout after {timeout_s:.0f}s"
                        ) from None
                    time.sleep(0.04)
        yield
    finally:
        if acquired:
            if sys.platform == "win32":
                import msvcrt

                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl

                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
        fh.close()
