"""Waiting cross-process locks on persistent sidecars beside data files."""
from __future__ import annotations

import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def file_lock(path: Path, *, poll_interval: float = 0.05, timeout_s: float = 10.0) -> Iterator[None]:
    """Lock a data path across processes until this context exits.

    The sidecar stays in place so waiting processes always lock the same file.
    Locks are released by the OS if a process exits. This lock is non-reentrant,
    so callers must acquire it once around their entire read-modify-write.
    Passing a data path under a temporary root isolates both data and locks.
    """
    if poll_interval <= 0 or timeout_s < 0:
        raise ValueError("poll_interval must be positive and timeout_s nonnegative")
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            # Windows byte-range locks need a byte, including for a new store.
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()

            def acquire():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def release():
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def acquire():
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            def release():
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

        deadline = time.monotonic() + timeout_s
        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"data file lock timed out: {path}") from exc
                time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))
        try:
            yield
        finally:
            release()
