"""Nonblocking per-tag process lock for live engine instances."""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from pa_engine.config import ROOT


class InstanceLockError(RuntimeError):
    """Raised when another process already owns the tag lock."""


class InstanceLock:
    """Exclusive advisory lock keyed by tag, held until release or process exit."""

    def __init__(self, tag: str, lock_dir: str | os.PathLike[str] | None = None):
        self.tag = str(tag or "")
        root = Path(lock_dir) if lock_dir is not None else ROOT / "data" / "locks"
        digest = hashlib.sha256(self.tag.encode("utf-8")).hexdigest()
        self.path = root / f"engine-{digest}.lock"
        self._fh = None
        self._locked = False

    def acquire(self) -> "InstanceLock":
        if self._locked:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt
                self._fh.seek(0, os.SEEK_END)
                if self._fh.tell() == 0:
                    self._fh.write(b"\0")
                    self._fh.flush()
                self._fh.seek(0)
                try:
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise InstanceLockError(f"live engine tag {self.tag!r} is already running") from exc
            else:
                import fcntl
                try:
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except (BlockingIOError, OSError) as exc:
                    raise InstanceLockError(f"live engine tag {self.tag!r} is already running") from exc
            self._locked = True
            return self
        except BaseException:
            self._fh.close()
            self._fh = None
            raise

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if self._locked:
                if sys.platform == "win32":
                    import msvcrt
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._locked = False
            self._fh.close()
            self._fh = None

    def __enter__(self) -> "InstanceLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()
