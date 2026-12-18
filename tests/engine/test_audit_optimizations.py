"""Offline regressions for audit optimizations. No live terminal or HTTP requests."""
from __future__ import annotations

import io
import json
import ssl
from collections import Counter
from dataclasses import fields

import pandas as pd
import pytest

from pa_engine.backtest import runner
from pa_engine.config import Params
from pa_engine.engine.core import EventLog
from pa_engine.notify import pushplus
from tests.engine.helpers import random_walk


@pytest.mark.parametrize("empty", [False, True])
def test_backtest_event_retention_preserves_results(monkeypatch, empty):
    bars = random_walk(650, seed=12)
    params = Params(version="audit-test")
    logs = []

    def capture_log(**kwargs):
        log = EventLog(**kwargs)
        logs.append(log)
        return log

    original = runner.Engine.on_bar_close

    def on_bar_close(self, bars, features, i):
        original(self, bars, features, i)
        # Exercise each reported count even if this synthetic sample has no signals.
        self.log.add("placed", id=f"test-{i}")
        self.log.add("blocked", reason="audit-risk")
        self.log.add("veto", reason="audit-filter")
        self.log.add("bar", i=i)

    monkeypatch.setattr(runner, "EventLog", capture_log)
    monkeypatch.setattr(runner.Engine, "on_bar_close", on_bar_close)
    start = int(bars.ts[300])
    end = start if empty else int(bars.ts[-1]) + bars.tf_ms
    kept = runner.run_backtest(params, bars, start_ms=start, end_ms=end, keep_events=True)
    streamed = runner.run_backtest(params, bars, start_ms=start, end_ms=end)
    pd.testing.assert_frame_equal(kept.trades, streamed.trades)
    for item in fields(kept):
        if item.name not in {"trades", "events", "seconds"}:
            assert getattr(kept, item.name) == getattr(streamed, item.name)
    assert logs[0].keep is True
    assert logs[1].keep is False
    assert callable(logs[1].sink)
    assert logs[1].events == streamed.events == []
    assert kept.placed == sum(e["kind"] == "placed" for e in kept.events)
    assert kept.blocked == Counter(e["reason"] for e in kept.events if e["kind"] == "blocked")
    assert kept.vetoed == Counter(e["reason"] for e in kept.events if e["kind"] == "veto")
    if not empty:
        assert len(kept.events) >= 4 * kept.bars
        assert kept.blocked["audit-risk"] == kept.bars
        assert kept.vetoed["audit-filter"] == kept.bars


@pytest.mark.parametrize("responses, expected", [
    ([200], True),
    ([ssl.SSLError("TLS failed"), 200], True),
    ([ssl.SSLError("TLS failed"), TimeoutError("timed out")], False),
    ([500], False),
])
def test_pushplus_only_uses_https(monkeypatch, responses, expected):
    calls = []
    outcomes = iter(responses)

    def fake_urlopen(req, timeout):
        calls.append((req, timeout))
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return io.BytesIO(json.dumps({"code": result, "msg": "test"}).encode())

    monkeypatch.setattr(pushplus.urllib.request, "urlopen", fake_urlopen)
    assert pushplus.pushplus_send("test-token", "test-title", "test-content", timeout=1.25) is expected
    assert len(calls) == len(responses)
    for req, timeout in calls:
        assert req.full_url == "https://www.pushplus.plus/send"
        assert timeout == 1.25
        assert json.loads(req.data) == {
            "token": "test-token", "title": "test-title", "content": "test-content", "template": "html",
        }


def test_notifier_keeps_delayed_https_retries(monkeypatch, tmp_path):
    urls = []
    waits = []

    def fake_urlopen(req, timeout):
        urls.append(req.full_url)
        if len(urls) < 5:
            raise ssl.SSLError("TLS failed")
        return io.BytesIO(b'{"code":200}')

    monkeypatch.setattr(pushplus.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(pushplus.time, "sleep", waits.append)
    log_path = tmp_path / "notify.jsonl"
    notifier = pushplus.Notifier(token="test-token", async_send=False,
                                 retry_waits=(5.0, 20.0, 60.0), log_path=log_path)
    notifier._deliver("title", "content", pushplus.Message("P0", "title"))
    assert urls == ["https://www.pushplus.plus/send"] * 5
    assert waits == [5.0, 20.0]
    assert json.loads(log_path.read_text(encoding="utf-8"))["ok"] is True
