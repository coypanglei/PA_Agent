from __future__ import annotations

import json
import threading
from pathlib import Path

from pa_agent.mt5_bridge import inbox_worker
from pa_agent.util.atomic_io import atomic_write_text, read_text_retry


def test_atomic_write_never_exposes_partial_json(tmp_path: Path):
    target = tmp_path / "plan.json"
    atomic_write_text(target, json.dumps({"v": 0}))
    stop = threading.Event()
    bad: list[str] = []

    def reader():
        while not stop.is_set():
            try:
                json.loads(read_text_retry(target))
            except FileNotFoundError:
                bad.append("missing")
            except json.JSONDecodeError:
                bad.append("partial")

    t = threading.Thread(target=reader)
    t.start()
    try:
        big = "x" * 200_000
        for i in range(60):
            atomic_write_text(target, json.dumps({"v": i, "pad": big}))
    finally:
        stop.set()
        t.join()
    assert bad == []
    assert json.loads(target.read_text(encoding="utf-8"))["v"] == 59


def test_atomic_write_leaves_no_json_temp_files(tmp_path: Path):
    atomic_write_text(tmp_path / "a.json", "{}")
    assert [p.name for p in tmp_path.glob("*.json")] == ["a.json"]
    assert list(tmp_path.glob("*.tmp")) == []


def test_duplicate_inbox_file_is_not_executed(tmp_path: Path, monkeypatch):
    inbox = tmp_path / "inbox"
    processed = inbox / "processed"
    skipped = inbox / "skipped"
    dups = inbox / "duplicates"
    processed.mkdir(parents=True)
    monkeypatch.setattr(inbox_worker, "PROCESSED_DIR", processed)
    monkeypatch.setattr(inbox_worker, "SKIPPED_DIR", skipped)
    monkeypatch.setattr(inbox_worker, "DUPLICATES_DIR", dups)

    name = "2026-12-04_10-12-22_XAUUSD_15m__shadow_no_cap.json"
    (processed / name).write_text("{}", encoding="utf-8")  # already handled once
    dup = inbox / name
    dup.write_text(json.dumps({"record_id": "x", "decision": {"order_type": "限价单"}}), encoding="utf-8")

    called = []
    monkeypatch.setattr(inbox_worker, "execute_decision", lambda *a, **k: called.append(1))

    msg = inbox_worker.process_inbox_file(dup, settings=object())
    assert "duplicate" in msg
    assert called == []
    assert not dup.exists() and (dups / name).exists()


def test_missing_inbox_file_is_not_an_error(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(inbox_worker, "PROCESSED_DIR", tmp_path / "p")
    monkeypatch.setattr(inbox_worker, "SKIPPED_DIR", tmp_path / "s")
    msg = inbox_worker.process_inbox_file(tmp_path / "gone.json", settings=object())
    assert "already handled" in msg
