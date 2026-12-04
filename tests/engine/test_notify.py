from __future__ import annotations

from pa_engine.notify import pushplus
from pa_engine.notify.alerts import daily_digest, event_alert
from pa_engine.notify.pushplus import Message, Notifier


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _notifier(tmp_path, clock, **kw):
    sent: list[tuple[str, str]] = []
    n = Notifier(lambda title, content: sent.append((title, content)) or True, async_send=False,
                 log_path=tmp_path / "notify.jsonl", clock=clock, **kw)
    return n, sent


def test_dedupe_and_cap(tmp_path):
    clock = Clock()
    n, sent = _notifier(tmp_path, clock, cooldown_s=60, daily_cap=1)
    assert n.notify(Message("P0", "a", key="k"))
    assert not n.notify(Message("P0", "a", key="k"))
    clock.t += 61
    assert n.notify(Message("P0", "a", key="k"))
    assert n.notify(Message("P1", "b"))
    assert not n.notify(Message("P1", "c"))
    assert n.notify(Message("P0", "d"))
    assert [s[0] for s in sent] == ["[PA引擎][P0] a", "[PA引擎][P0] a", "[PA引擎][P1] b", "[PA引擎][P0] d"]
    assert (tmp_path / "notify.jsonl").read_text(encoding="utf-8").count("\n") == 4


def test_disabled_without_token(monkeypatch, tmp_path):
    monkeypatch.delenv("PA_ENGINE_PUSHPLUS_TOKEN", raising=False)
    monkeypatch.delenv("PUSHPLUS_TOKEN", raising=False)
    monkeypatch.setattr(pushplus, "SETTINGS_JSON", tmp_path / "missing.json")
    assert not Notifier(async_send=False).enabled
    monkeypatch.setenv("PA_ENGINE_PUSHPLUS_TOKEN", "x")
    assert pushplus.resolve_token() == "x"


def test_event_policy():
    assert event_alert({"kind": "order_send", "ok": False, "what": "modify_sl", "req_comment": "pe:a:2"}).level == "P0"
    assert event_alert({"kind": "order_send", "ok": True, "what": "modify_sl"}) is None
    assert event_alert({"kind": "placed", "id": "a"}) is None
    assert event_alert({"kind": "blocked", "reason": "max_concurrent"}) is None
    halt = event_alert({"kind": "blocked", "reason": "daily_loss_limit"})
    assert halt.level == "P0" and halt.key == "halt:daily_loss_limit"
    fill = event_alert({"kind": "filled", "id": "a", "price": 2650.0, "setup": "range_fade", "side": -1,
                        "sl": 2655.0, "tp1": 2645.0, "tp_remote": 2635.0, "lots": 0.04})
    assert fill.level == "P1" and "空" in fill.title
    closed = event_alert({"kind": "closed", "r": -1.02, "reason": "sl",
                          "trade": {"setup": "range_fade", "side": 1, "entry": 1.0, "exit_price": 0.5,
                                    "meta": {"money": -26.9}}}, day_r=-2.0)
    assert closed.title == "平仓 -1.02R" and "当日累计 -2.00R" in closed.lines
    assert event_alert({"kind": "tp1", "new_sl": None}).level == "P0"


def test_daily_digest():
    assert daily_digest([{"kind": "order_send", "ok": True, "what": "cancel expired"}], day_label="12-05", equity=1.0) is None
    rows = [{"kind": "bar"}] * 3 + [
        {"kind": "placed"}, {"kind": "placed"}, {"kind": "filled"},
        {"kind": "order_send", "ok": True, "what": "cancel expired"},
        {"kind": "closed", "r": 1.5, "trade": {"setup": "range_fade"}},
        {"kind": "closed", "r": -1.0, "trade": {"setup": "failed_breakout"}},
    ]
    msg = daily_digest(rows, day_label="12-04", equity=2700.0)
    assert msg.level == "P2" and msg.title == "日报 12-04 +0.50R"
    assert any("expired 1" in line for line in msg.lines)
