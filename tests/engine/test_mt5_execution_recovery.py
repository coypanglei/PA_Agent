"""Durable execution tests use fake MT5 and temporary state only."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pa_engine.engine.state_store import EngineState
from tests.engine.test_mt5_cancel import signal
from tests.engine.test_mt5_sync_safety import setup_broker


def place_broker(tmp_path):
    b = setup_broker(tmp_path)
    b.state.trades.clear()
    b._orders = []
    b.mt5.account_info = Mock(return_value=SimpleNamespace(equity=2600))
    b.mt5.symbol_info_tick = Mock(return_value=SimpleNamespace(bid=100, ask=100.1))
    b.mt5.symbol_info = Mock(return_value=SimpleNamespace(filling_mode=1))
    for key, value in {"ORDER_FILLING_FOK":0,"TRADE_ACTION_PENDING":5,"ORDER_TYPE_BUY_STOP":4,
                       "ORDER_TIME_SPECIFIED":2,"TRADE_RETCODE_DONE_PARTIAL":10010}.items():
        setattr(b.mt5, key, value)
    b.deviation = 30
    return b


@pytest.mark.parametrize("field,value", [("entry",float("nan")),("stop",float("inf")),
                                             ("tp1",0.0),("side",0),("entry_type","unknown")])
def test_invalid_order_never_reaches_broker(tmp_path, field, value):
    b = place_broker(tmp_path)
    sig = signal("new")
    setattr(sig, field, value)
    assert not b.place(sig)
    b.mt5.order_send.assert_not_called()
    assert not b.state.trades


@pytest.mark.parametrize("field,value", [("equity",float("nan")),("risk_pct",0),
                                             ("stop_distance",float("inf"))])
def test_invalid_sizing_inputs_rejected(field, value):
    from pa_engine.risk.sizing import size_lots
    from pa_engine.data.store import SymbolSpec
    kw = dict(equity=2600, risk_pct=1, stop_distance=2, tp1_frac=0.5, max_overshoot=1.5)
    kw[field] = value
    assert size_lots(SymbolSpec("TEST"), **kw) == (0.0,0.0,"bad_inputs")


def test_intent_is_durable_before_send_and_prevents_restart_duplicate(tmp_path):
    b = place_broker(tmp_path)
    def interrupted(req):
        disk = EngineState.load(b.state.path)
        assert disk.trades["new"].send_state == "unknown"
        raise RuntimeError("crash after server acceptance")
    b.mt5.order_send.side_effect = interrupted
    with pytest.raises(RuntimeError, match="crash"):
        b.place(signal("new"))
    b.state = EngineState.load(b.state.path)
    assert not b.place(signal("new"))
    assert not b.place(signal("another"))
    assert [s.id for s in b.pending()] == ["new"]
    assert b.mt5.order_send.call_count == 1


@pytest.mark.parametrize("retcode", [10006, 10013, 10019, 10024])
def test_definitive_rejection_releases_intent(tmp_path, retcode):
    b = place_broker(tmp_path)
    b.mt5.order_send.return_value = SimpleNamespace(retcode=retcode, order=0)
    assert not b.place(signal("new"))
    assert not b.state.trades
    assert not EngineState.load(b.state.path).trades


def test_legal_zero_features_are_not_replaced_with_defaults():
    from pa_engine.risk.pa_sizing import pa_risk_mult
    assert pa_risk_mult({"close_pos": 0.0, "body_ratio": 0.0}, 1) == 0.6
    assert pa_risk_mult({"close_pos": 0.0, "body_ratio": 0.0}, -1) == 1.0


def test_missing_response_keeps_unknown_intent(tmp_path):
    b = place_broker(tmp_path)
    b.mt5.order_send.return_value = None
    assert not b.place(signal("new"))
    assert EngineState.load(b.state.path).trades["new"].send_state == "unknown"


def test_market_conversion_cannot_increase_approved_cash_risk(tmp_path):
    b = place_broker(tmp_path)
    b.mt5.symbol_info_tick.return_value = SimpleNamespace(bid=101.9, ask=102.0)
    b.mt5.TRADE_ACTION_DEAL, b.mt5.ORDER_TYPE_BUY, b.mt5.ORDER_TIME_GTC = 1, 0, 0
    b.mt5.order_send.return_value = SimpleNamespace(retcode=10009, order=123)
    sig = signal("new")
    sig.meta.update(lots=0.1, partial_lots=0.04)
    assert b.place(sig)
    req = b.mt5.order_send.call_args.args[0]
    assert req["volume"] * (req["price"] - req["sl"]) <= 0.1 * 2.0
    assert req["volume"] == pytest.approx(0.06)


def test_event_failure_does_not_lose_accepted_partial_order(tmp_path):
    b = place_broker(tmp_path)
    b.on_event.side_effect = OSError("disk full")
    b.mt5.order_send.return_value = SimpleNamespace(retcode=10010, order=123)
    assert b.place(signal("new"))
    lt = EngineState.load(b.state.path).trades["new"]
    assert lt.order == 123 and lt.send_state == "accepted"


def test_unknown_intent_recovers_expired_order_from_history(tmp_path):
    b = place_broker(tmp_path)
    b.mt5.order_send.return_value = None
    assert not b.place(signal("new"))
    b.mt5.history_orders_get.return_value = (SimpleNamespace(
        symbol="XAUUSD", magic=20270001, comment="pe:test:new", ticket=123, state=6),)
    b._recover_unknown("new", b.state.trades["new"])
    lt = EngineState.load(b.state.path).trades["new"]
    assert lt.order == 123 and lt.send_state == "accepted"
    assert b._pending_terminal(lt)


@pytest.mark.parametrize("existing_sl", [99.0, 100.8])
def test_clipped_stop_does_not_confirm_requested_protection(tmp_path, existing_sl):
    b, p, eng = tp1_broker(tmp_path)
    del b.modify_sl
    p.sl = existing_sl
    b.mt5.symbol_info = Mock(return_value=SimpleNamespace(trade_stops_level=19, point=0.01))
    b.mt5.symbol_info_tick = Mock(return_value=SimpleNamespace(bid=100.9, ask=101.0))
    b.mt5.TRADE_ACTION_SLTP = 6
    b.mt5.order_send.return_value = SimpleNamespace(retcode=10009)
    assert not b.modify_sl("old", 101.0)
    if existing_sl == 99.0:
        assert b.mt5.order_send.call_args.args[0]["sl"] == 100.7
    else:
        b.mt5.order_send.assert_not_called()


def test_storage_failure_prevents_send(tmp_path, monkeypatch):
    b = place_broker(tmp_path)
    monkeypatch.setattr(b.state, "save", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        b.place(signal("new"))
    b.mt5.order_send.assert_not_called()
    assert not b.state.trades


def tp1_broker(tmp_path):
    b = setup_broker(tmp_path, filled=True)
    b.state.trades["old"].partial_lots = 0.04
    p = SimpleNamespace(ticket=42, comment="pe:test:old", volume=0.1, price_open=101.0,
                        sl=99.0, tp=107.0, type=0)
    b._positions = [p]
    b.mt5.POSITION_TYPE_BUY = 0
    b.refresh = Mock()
    b._market_close = Mock(return_value=False)
    b.modify_sl = Mock(return_value=True)
    return b, p, SimpleNamespace(on_tp1=Mock(return_value=101.0))


def test_tp1_save_failure_before_send_does_not_latch_request(tmp_path, monkeypatch):
    b, p, eng = tp1_broker(tmp_path)
    lt = b.state.trades["old"]
    lt.tp1_target_volume = 0.06
    monkeypatch.setattr(b.state, "save", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        b._take_tp1(eng, "old", lt, p)
    assert not lt.tp1_close_requested
    b._market_close.assert_not_called()


def test_tp1_unknown_close_never_blindly_repeats_after_reload(tmp_path):
    b, p, eng = tp1_broker(tmp_path)
    assert not b._take_tp1(eng, "old", b.state.trades["old"], p)
    b.state = EngineState.load(b.state.path)
    assert not b._take_tp1(eng, "old", b.state.trades["old"], p)
    b._market_close.assert_called_once()
    assert b.state.trades["old"].tp1_target_volume == 0.06


@pytest.mark.parametrize("retcode", [10006, 10010])
def test_tp1_terminal_attempt_can_retry_remaining_volume(tmp_path, retcode):
    b, p, eng = tp1_broker(tmp_path)
    def finish_attempt(*args):
        b._last_close_filling = 1  # IOC has no active residual after DONE_PARTIAL.
        b._last_send_response = SimpleNamespace(retcode=retcode)
        if retcode == 10010:
            p.volume = 0.08
        return False
    b._market_close.side_effect = finish_attempt
    assert not b._take_tp1(eng, "old", b.state.trades["old"], p)
    assert not b.state.trades["old"].tp1_close_requested
    b.state = EngineState.load(b.state.path)
    b._take_tp1(eng, "old", b.state.trades["old"], p)
    assert b._market_close.call_count == 2
    expected = 0.02 if retcode == 10010 else 0.04
    assert b._market_close.call_args.args[1] == expected


def test_tp1_return_partial_waits_for_residual_terminal_history(tmp_path):
    b, p, eng = tp1_broker(tmp_path)
    def partial(*args):
        b._last_close_filling = 2
        b._last_send_response = SimpleNamespace(retcode=10010, order=999)
        p.volume = 0.08
        return True
    b._market_close.side_effect = partial
    assert not b._take_tp1(eng, "old", b.state.trades["old"], p)
    b.state = EngineState.load(b.state.path)
    assert b.state.trades["old"].tp1_close_order == 999
    assert not b._take_tp1(eng, "old", b.state.trades["old"], p)
    b._market_close.assert_called_once()
    b.mt5.history_orders_get.return_value = (SimpleNamespace(state=2),)
    b._take_tp1(eng, "old", b.state.trades["old"], p)
    assert b._market_close.call_count == 2
    assert b._market_close.call_args.args[1] == 0.02


def test_tp1_reconciles_reduced_volume_without_second_close(tmp_path):
    b, p, eng = tp1_broker(tmp_path)
    assert not b._take_tp1(eng, "old", b.state.trades["old"], p)
    b.state = EngineState.load(b.state.path)
    p.volume = 0.06
    assert b._take_tp1(eng, "old", b.state.trades["old"], p)
    b._market_close.assert_called_once()
    assert EngineState.load(b.state.path).trades["old"].tp1_done


def test_event_sink_failure_does_not_interrupt_risk_accounting():
    from pa_engine.engine.core import Engine, EventLog
    from pa_engine.config import Params
    from pa_engine.core.types import Trade
    sink = Mock(side_effect=OSError("log unavailable"))
    eng = Engine(Params(version="test"), Mock(), log=EventLog(sink=sink))
    trade = Trade(trade_id="x", signal_id="x", setup="t", side=1, signal_ts=0,
                  entry_ts=0, exit_ts=900000, entry=101, init_sl=99, exit_price=99,
                  r=-1, mae_r=-1, mfe_r=0, bars_held=1, exit_reason="sl", regime="", zone_id=None)
    eng.on_trade_closed(trade)
    assert eng.book.realized_r == -1 and eng.book.consecutive_losses == 1


def test_full_close_unknown_result_is_not_repeated(tmp_path):
    b, p, eng = tp1_broker(tmp_path)
    b.close_position("old", "time_stop")
    b.state = EngineState.load(b.state.path)
    b.close_position("old", "time_stop")
    b._market_close.assert_called_once()
    assert b.state.trades["old"].close_requested
    assert b.state.trades["old"].close_reason == "time_stop"


def test_unresolved_tp1_generates_urgent_alert():
    from pa_engine.notify.alerts import event_alert
    msg = event_alert({"kind":"tp1_unresolved", "id":"x", "current_volume":0.1, "target_volume":0.06})
    assert msg.level == "P0"


def test_tp1_failed_stop_retries_without_repeating_partial_close(tmp_path):
    b, p, eng = tp1_broker(tmp_path)
    lt = b.state.trades["old"]
    lt.tp1_target_volume = 0.06
    p.volume = 0.06
    b.modify_sl.return_value = False
    assert b._take_tp1(eng, "old", lt, p)
    assert lt.tp1_done and lt.tp1_sl_pending
    b.modify_sl.return_value = True
    b._protect_tp1(eng, "old", lt)
    assert not lt.tp1_sl_pending
    b._market_close.assert_not_called()
