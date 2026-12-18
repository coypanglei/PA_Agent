"""Cancellation regressions with fake MT5 only. Never initialize a terminal."""
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pa_engine.config import Params, with_overrides
from pa_engine.core.types import Signal
from pa_engine.engine.core import Engine
from pa_engine.engine.state_store import EngineState, LiveTrade
from pa_engine.exec.mt5_broker import Mt5Broker
from pa_engine.exec.sim_broker import SimBroker
from pa_engine.features.compute import compute_features
from tests.engine.helpers import T0, frame


def signal(sid="old", side=1):
    return Signal(id=sid, setup="t", side=side, entry_type="stop", entry=101.0,
                  stop=99.0, tp1=103.0, tp_remote=107.0, ts=T0,
                  expires_ts=T0 + 100 * 900_000)


def broker(tmp_path, *, retcode=10009, dry=False, has_order=True, filled=False):
    b = Mt5Broker.__new__(Mt5Broker)
    b.tag, b.symbol, b.dry = "test", "XAUUSD", dry
    b.state = EngineState(path=tmp_path / "state.json")
    b.state.trades["old"] = LiveTrade(signal=asdict(signal()), lots=0.1, order=42,
                                      fill_price=101.0 if filled else None)
    b.state.save()
    b._orders = [SimpleNamespace(ticket=42, comment="pe:test:old")] if has_order else []
    b._positions = []
    b.on_event = Mock()
    b.mt5 = SimpleNamespace(TRADE_ACTION_REMOVE=8, TRADE_RETCODE_DONE=10009,
                            TRADE_RETCODE_PLACED=10008,
                            order_send=Mock(return_value=None if retcode is None else SimpleNamespace(retcode=retcode)),
                            last_error=Mock(return_value=(0, "fake")))
    return b


@pytest.mark.parametrize("retcode", [None, 10006, 10008])
def test_unconfirmed_cancel_preserves_order_and_risk(tmp_path, retcode):
    b = broker(tmp_path, retcode=retcode)
    b.cancel("old", "replaced")
    assert [s.id for s in b.pending()] == ["old"]
    assert "old" in EngineState.load(b.state.path).trades
    assert Engine(Params(version="test"), b).open_risk_r() == 1.0


def test_confirmed_cancel_removes_and_persists(tmp_path):
    b = broker(tmp_path)
    b.cancel("old", "expired")
    assert not b.pending()
    assert not EngineState.load(b.state.path).trades
    b.mt5.order_send.assert_called_once_with({"action": 8, "order": 42})


def test_missing_snapshot_keeps_record_for_reconciliation(tmp_path):
    b = broker(tmp_path, has_order=False)
    b.cancel("old", "replaced")
    assert [s.id for s in b.pending()] == ["old"]
    assert "old" in EngineState.load(b.state.path).trades
    b.mt5.order_send.assert_not_called()


def test_send_exception_keeps_record(tmp_path):
    b = broker(tmp_path)
    b.mt5.order_send.side_effect = RuntimeError("connection lost")
    with pytest.raises(RuntimeError, match="connection lost"):
        b.cancel("old", "expired")
    assert "old" in b.state.trades
    assert "old" in EngineState.load(b.state.path).trades


def test_dry_cancel_removes_simulated_record_without_send(tmp_path):
    b = broker(tmp_path, dry=True, has_order=False)
    b.cancel("old", "expired")
    assert not b.state.trades
    assert not EngineState.load(b.state.path).trades
    b.mt5.order_send.assert_not_called()


def test_cancel_never_removes_filled_record(tmp_path):
    b = broker(tmp_path, filled=True)
    b.cancel("old", "expired")
    assert "old" in b.state.trades
    b.mt5.order_send.assert_not_called()


@pytest.mark.parametrize("cancel_succeeds", [False, True])
def test_replacement_requires_old_order_to_leave_pending(monkeypatch, cancel_succeeds):
    p = with_overrides(Params(version="test"), {"session.flat_at": None,
                      "session.entry_start": "00:00", "session.entry_end": "23:59"})
    bars = frame([(100, 101, 99, 100)] * 4)
    f = compute_features(bars, p.features, p.regime)
    b = SimBroker(p, bars, f)
    b.place(signal())
    if not cancel_succeeds:
        monkeypatch.setattr(b, "cancel", lambda sid, reason: None)
    monkeypatch.setattr("pa_engine.engine.core.scan", lambda ctx, i: [signal("new")])
    eng = Engine(p, b)
    placed = eng.on_bar_close(bars, f, 2)
    assert [s.id for s in placed] == (["new"] if cancel_succeeds else [])
    assert [s.id for s in b.pending()] == (["new"] if cancel_succeeds else ["old"])
    if not cancel_succeeds:
        assert any(e.get("reason") == "replacement_cancel_unconfirmed" for e in eng.log.events)
