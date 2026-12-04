"""Crash/race-safe file writes for state that other processes read while we write.

The inbox and open-plan JSON files are written by the PA process and read by the ``serve``
process. A plain ``Path.write_text`` truncates first, so a reader can see an empty or half-written
file (``JSONDecodeError`` -> the plan is silently skipped, or an inbox order is dropped).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def read_text_retry(path: Path, *, encoding: str = "utf-8", attempts: int = 20) -> str:
    """``read_text`` that rides out the instant an atomic replace swaps the file (Windows
    raises ``PermissionError`` for readers during ``os.replace``)."""
    import time

    path = Path(path)
    for i in range(max(1, attempts)):
        try:
            return path.read_text(encoding=encoding)
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.02)
    raise RuntimeError("unreachable")


def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Write ``text`` to ``path`` so readers see either the old or the new content, never a mix.

    The temp file keeps a non-``.json`` suffix so ``glob("*.json")`` scanners never pick it up.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        # os.replace is atomic on the same volume (also on Windows, as long as no reader holds
        # the target open without FILE_SHARE_DELETE; retry briefly for that case).
        last: Exception | None = None
        for _ in range(20):
            try:
                os.replace(tmp_name, path)
                return
            except PermissionError as exc:  # reader has the file open on Windows
                last = exc
                import time

                time.sleep(0.05)
        if last is not None:
            raise last
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
