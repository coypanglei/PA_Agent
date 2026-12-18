"""Per-tag live engine lock tests, without MT5 access."""
import multiprocessing
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pa_engine.live.instance_lock import InstanceLock, InstanceLockError


def test_same_process_duplicate_handle_rejected_and_different_tag_allowed(tmp_path):
    first = InstanceLock("same", tmp_path).acquire()
    try:
        with pytest.raises(InstanceLockError):
            InstanceLock("same", tmp_path).acquire()
        with InstanceLock("different", tmp_path):
            pass
    finally:
        first.release()


def test_release_allows_reacquisition(tmp_path):
    with InstanceLock("tag", tmp_path):
        pass
    with InstanceLock("tag", tmp_path):
        pass


def test_child_process_observes_real_lock_contention(tmp_path):
    lock = InstanceLock("child", tmp_path).acquire()
    try:
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "from pa_engine.live.instance_lock import InstanceLock, InstanceLockError; "
            "lock=InstanceLock('child', sys.argv[2]); "
            "\ntry: lock.acquire()\nexcept InstanceLockError: raise SystemExit(0)\n"
            "raise SystemExit(7)"
        )
        root = Path(__file__).resolve().parents[2]
        result = subprocess.run([sys.executable, "-c", code, str(root), str(tmp_path)],
                                capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
    finally:
        lock.release()


def test_cli_lock_failure_never_constructs_runner(tmp_path, monkeypatch):
    # CLI wiring is intentionally tested by source-level invocation with startup patched.
    # The lock itself is exercised above; this test ensures failure is caught at CLI boundary.
    from tools import eng_live
    monkeypatch.setattr(eng_live, "LOG_DIR", tmp_path)
    monkeypatch.setattr(eng_live, "load_params", lambda _: type("P", (), {"version": "cli"})())
    monkeypatch.setattr(eng_live, "InstanceLock", lambda tag: _BusyLock())
    monkeypatch.setattr(eng_live, "LiveRunner", lambda *a, **k: pytest.fail("runner must not start"))
    monkeypatch.setattr(sys, "argv", ["eng_live.py"])
    assert eng_live.main() == 2


class _BusyLock:
    def __enter__(self):
        raise InstanceLockError("busy")
    def __exit__(self, *args):
        pass
