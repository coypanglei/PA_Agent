"""Failed snapshots and delayed history must never release live exposure."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pa_engine.config import Params
from pa_engine.data.store import SymbolSpec
from pa_engine.engine.core import Engine
from pa_engine.engine.state_store import EngineState
from tests.engine.test_mt5_cancel import broker, signal


def setup_broker(tmp_path, *, filled=False):
    b = broker(tmp_path, filled=filled)
    b.magic_base = 20270000
    b.spec = SymbolSpec("XAUUSD")
    b.p = Params(version="test")
    b.tf_ms = 900_000
    b._reported = set()
    b.mt5.account_info = Mock(return_value=SimpleNamespace(login=1234, server="fake", equity=2600))
    b.mt5.orders_get = Mock(return_value=())
    b.mt5.positions_get = Mock(return_value=())
    b.mt5.symbol_info_tick = Mock(return_value=None)
    b.mt5.history_deals_get = Mock(return_value=())
    b.mt5.history_orders_get = Mock(return_value=())
    b.mt5.DEAL_ENTRY_IN, b.mt5.DEAL_ENTRY_OUT, b.mt5.DEAL_ENTRY_OUT_BY = 0, 1, 3
    b.mt5.ORDER_STATE_CANCELED = 2
    b.mt5.ORDER_STATE_EXPIRED = 6
    b.mt5.ORDER_STATE_REJECTED = 5
    if filled:
        b.state.trades["old"].position = 42
        b.state.trades["old"].init_sl = 99.0
    b.state.save()
    return b


@pytest.mark.parametrize("failed", ["orders_get", "positions_get"])
@pytest.mark.parametrize("filled", [False, True])
def test_failed_snapshot_preserves_both_snapshots_and_state(tmp_path, failed, filled):
    b = setup_broker(tmp_path, filled=filled)
    old_orders, old_positions = b._orders, b._positions
    getattr(b.mt5, failed).return_value = None
    with pytest.raises(RuntimeError, match=failed):
        b.sync(Engine(b.p, b))
    assert b._orders is old_orders and b._positions is old_positions
    assert "old" in b.state.trades
    assert "old" in EngineState.load(b.state.path).trades


@pytest.mark.parametrize("history", [None, ()])
@pytest.mark.parametrize("filled", [False, True])
def test_missing_history_keeps_exposure(tmp_path, history, filled):
    b = setup_broker(tmp_path, filled=filled)
    b.mt5.history_deals_get.return_value = history
    with pytest.raises(RuntimeError, match="history unresolved"):
        b.sync(Engine(b.p, b))
    assert "old" in b.state.trades
    assert "old" in EngineState.load(b.state.path).trades


def test_account_switch_never_reconciles_another_account(tmp_path):
    b = setup_broker(tmp_path)
    b.state.account_key = "original:999"
    b.state.save()
    with pytest.raises(RuntimeError, match="account differs"):
        b.sync(Engine(b.p, b))
    b.mt5.orders_get.assert_not_called()
    assert "old" in b.state.trades


def test_completed_signal_survives_reload_and_cannot_replay(tmp_path):
    b = setup_broker(tmp_path)
    b.cancel("old", "expired")
    b.state = EngineState.load(b.state.path)
    assert "old" in b.state.completed_ids
    assert not b.place(signal())


def test_confirmed_cancelled_history_releases_pending(tmp_path):
    b = setup_broker(tmp_path)
    b.mt5.history_orders_get.return_value = (SimpleNamespace(state=2),)
    b.sync(Engine(b.p, b))
    assert not b.state.trades


def test_entry_only_history_is_not_a_closed_trade(tmp_path):
    b = setup_broker(tmp_path, filled=True)
    b.mt5.history_deals_get.return_value = (SimpleNamespace(entry=0, volume=0.1),)
    with pytest.raises(RuntimeError, match="history unresolved"):
        b.sync(Engine(b.p, b))
    assert "old" in b.state.trades


def test_partial_exit_history_is_not_a_closed_trade(tmp_path):
    b = setup_broker(tmp_path, filled=True)
    b.mt5.history_deals_get.return_value = (SimpleNamespace(entry=0, volume=0.1),
                                           SimpleNamespace(entry=1, volume=0.04))
    with pytest.raises(RuntimeError, match="history unresolved"):
        b.sync(Engine(b.p, b))
    assert "old" in b.state.trades
