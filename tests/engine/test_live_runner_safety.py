"""Runner safety tests use fake MT5 and temporary state only."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from pa_engine.data.mt5_history import rates_to_df
from pa_engine.data.store import SymbolSpec
from pa_engine.live import runner as live


@pytest.fixture(autouse=True)
def _protect_real_settings_json():
    # Override the parent fixture. These tests never need real configuration.
    yield


DT = np.dtype([("time", "<i8"), ("open", "<f8"), ("high", "<f8"),
               ("low", "<f8"), ("close", "<f8"), ("tick_volume", "<i8"), ("spread", "<i4")])


class FakeMt5:
    TIMEFRAME_M15 = 15

    def __init__(self, n=301):
        self.rates = np.zeros(n, dtype=DT)
        # Fixed winter server time UTC+2, with the last row forming.
        self.rates["time"] = 1796364000 + np.arange(n) * 900
        for field in ("open", "high", "low", "close"):
            self.rates[field] = 2000
        self.requests = []
        self.info = SimpleNamespace(connected=True)
        self.initialize = Mock(return_value=True)
        self.symbol_select = Mock(return_value=True)

    def terminal_info(self):
        return self.info

    def copy_rates_from_pos(self, symbol, tf, pos, count):
        self.requests.append(count)
        return None if self.rates is None else self.rates[-count:]


@pytest.fixture
def runner(tmp_path, monkeypatch):
    r = live.LiveRunner.__new__(live.LiveRunner)
    r.mt5 = FakeMt5()
    r.p = SimpleNamespace(symbol="XAUUSD", version="test", features=object(), regime=object(),
                          big_cycle=SimpleNamespace(htf_enabled=False),
                          session=SimpleNamespace(flat_at=None, tz_offset_hours=0),
                          exits=SimpleNamespace(max_bars_in_trade=0))
    r.cfg = live.LiveConfig(store_bars=False)
    r.tf, r.tf_ms = "M15", 900_000
    r.spec = SymbolSpec("XAUUSD")
    r.state = SimpleNamespace(last_bar_ts=0, book={}, trades={}, save=Mock())
    r.engine = SimpleNamespace(book=SimpleNamespace(day=0, realized_r=0., consecutive_losses=0),
                               on_bar_close=Mock(return_value=[]))
    r.broker = Mock()
    r.broker.pending.return_value = []
    r.broker.positions.return_value = []
    r.notifier = Mock()
    r.paths = {"health": tmp_path / "health.json"}
    r.errors, r.last_error, r.last_success_ts = 0, None, None
    r._prepared_bars = r._prepared_features = None
    r._m1_synced = 0.
    r._event = Mock()
    r.maybe_digest = Mock()
    r._equity = Mock(return_value=None)
    r.features = SimpleNamespace(regime_name=lambda i: "test")
    monkeypatch.setattr(live, "compute_features", Mock(return_value=r.features))
    monkeypatch.setattr(live, "load_df", Mock(return_value=rates_to_df(r.mt5.rates[:0], .01)))
    r.now = int(rates_to_df(r.mt5.rates, .01)["ts"].iloc[-1]) + r.tf_ms + 1000
    monkeypatch.setattr(live, "_now_ms", lambda: r.now)
    monkeypatch.setattr(live, "is_weekend_closed", lambda *args: False)
    return r


def test_same_bar_only_probes_two_and_keeps_syncing(runner, monkeypatch):
    r = runner
    assert r.step()
    assert r.mt5.requests == [2, 30001]
    assert r.broker.method_calls[0][0] == "set_features"
    assert r.broker.method_calls[1][0] == "sync"
    monkeypatch.setattr(live, "load_df", Mock(side_effect=AssertionError("parquet read")))
    r._bars = Mock(side_effect=AssertionError("long window read"))
    assert not r.step()
    assert r.mt5.requests == [2, 30001, 2]
    assert r.broker.sync.call_count == 2
    assert live.compute_features.call_count == 1
    r.engine.on_bar_close.assert_called_once()


def test_first_poll_prepares_atr_even_if_persisted_bar_is_current(runner):
    r = runner
    r.state.last_bar_ts = r.now - r.tf_ms - 1000
    assert not r.step()
    r.broker.set_features.assert_called_once()
    r.broker.sync.assert_called_once_with(r.engine)
    r.engine.on_bar_close.assert_not_called()


def test_new_bar_updates_features_before_sync(runner):
    r = runner
    r.step()
    r.broker.reset_mock()
    r.mt5.rates["time"] += 900
    r.now += r.tf_ms
    assert r.step()
    assert r.mt5.requests == [2, 30001, 2, 30001]
    assert r.broker.method_calls[0][0] == "set_features"
    assert r.broker.method_calls[1][0] == "sync"
    assert int(r.broker.set_features.call_args.args[0].ts[-1]) == r.state.last_bar_ts


def test_default_warmup_keeps_30000_closed_bars(runner):
    r = runner
    r.mt5 = FakeMt5(30001)
    r.p.big_cycle.htf_enabled = True
    r.now = int(rates_to_df(r.mt5.rates, .01)["ts"].iloc[-1]) + r.tf_ms + 1000
    assert r.step()
    assert len(r.broker.set_features.call_args.args[0]) == 30000
    assert r.cfg.window_bars == 30000


def test_weekly_gate_still_rejects_short_history(runner):
    runner.p.big_cycle.htf_enabled = True
    with pytest.raises(RuntimeError, match="weekly gate needs"):
        runner.step()
    runner.engine.on_bar_close.assert_not_called()


@pytest.mark.parametrize("age", [-1, 900001])
def test_old_or_future_bars_block_entries_but_keep_sync(runner, age):
    r = runner
    r.now = int(rates_to_df(r.mt5.rates, .01)["ts"].iloc[-1]) + r.tf_ms + age
    for _ in range(2):
        with pytest.raises(RuntimeError, match="stale or future"):
            r.step()
    assert r.mt5.requests == [2, 30001, 2]
    assert r.broker.sync.call_count == 2
    assert r.state.last_bar_ts == 0
    r.engine.on_bar_close.assert_not_called()


def test_freshness_allows_exactly_one_period_delay(runner):
    runner.now += runner.tf_ms - 1000
    assert runner.step()


@pytest.mark.parametrize("rates", [None, np.zeros(0, dtype=DT), np.zeros(1, dtype=DT)])
def test_missing_closed_probe_fails_without_long_read(runner, rates):
    runner.mt5.rates = rates
    with pytest.raises(RuntimeError, match="probe returned no bars"):
        runner.step()
    assert runner.mt5.requests == [2]
    runner.broker.sync.assert_called_once_with(runner.engine)
    runner.engine.on_bar_close.assert_not_called()


@pytest.mark.parametrize("connected", [None, False])
def test_connect_rejects_unavailable_or_disconnected_terminal(runner, connected):
    runner.mt5.info = None if connected is None else SimpleNamespace(connected=False)
    with pytest.raises(RuntimeError, match="unavailable|not connected"):
        runner._connect()
    assert runner.mt5.initialize.call_count == int(connected is None)


def test_stale_feed_still_expires_pending_and_times_out_positions(runner):
    r = runner
    r.now += 3 * r.tf_ms
    r.p.exits.max_bars_in_trade = 2
    r.broker.pending.return_value = [SimpleNamespace(id="pending", ts=r.now - 10 * r.tf_ms, expires_ts=r.now)]
    r.broker.positions.return_value = [SimpleNamespace(id="position", fill_ts=r.now - 4 * r.tf_ms)]
    with pytest.raises(RuntimeError, match="stale"):
        r.step()
    r.broker.cancel.assert_called_once_with("pending", "expired")
    r.broker.close_position.assert_called_once_with("position", "time_stop")
    r.engine.on_bar_close.assert_not_called()


def test_recovery_detects_flat_crossing_over_multiple_days(runner):
    r = runner
    r.p.session.flat_at = "23:00"
    r.p.session.tz_offset_hours = 8
    local_day = (r.now + 8 * 3600000) // 86400000
    r.now = local_day * 86400000 + 10 * 3600000 - 8 * 3600000
    old = r.now - 2 * 86400000
    r.broker.pending.return_value = [SimpleNamespace(id="pending", ts=old, expires_ts=r.now + 86400000)]
    r.broker.positions.return_value = [SimpleNamespace(id="position", fill_ts=old)]
    r._recover_clock_actions(r.now)
    r.broker.cancel.assert_called_once_with("pending", "session_flat")
    r.broker.close_position.assert_called_once_with("position", "session_flat")


def test_successful_poll_clears_error_and_advances_success_health(runner):
    r = runner
    r.errors, r.last_error = 3, "old failure"
    r.run(once=True)
    health = json.loads(r.paths["health"].read_text())
    assert health["last_error"] is None
    assert health["errors"] == 0
    assert health["last_success_ts"] == r.now


def test_successful_same_bar_poll_updates_health(runner):
    r = runner
    r.step()
    r.errors, r.last_error = 1, "previous failure"
    r.now += 1000
    r.run(once=True)
    health = json.loads(r.paths["health"].read_text())
    assert health["last_error"] is None
    assert health["last_success_ts"] == r.now
    r.engine.on_bar_close.assert_called_once()


def test_probe_regression_never_replays_entries(runner):
    r = runner
    r.step()
    r.mt5.rates["time"] -= 900
    with pytest.raises(RuntimeError, match="regressed"):
        r.step()
    r.engine.on_bar_close.assert_called_once()


def test_bar_closing_between_probe_and_window_is_allowed(runner):
    r = runner
    original = r._bars

    def fetch_next_bar():
        r.mt5.rates["time"] += 900
        r.now += r.tf_ms
        return original()

    r._bars = fetch_next_bar
    assert r.step()
    r.engine.on_bar_close.assert_called_once()


def test_history_behind_probe_never_processes_older_signals(runner):
    r = runner
    _, old_bars = r._bars()
    r._bars = Mock(return_value=(None, old_bars))
    r.mt5.rates["time"] += 900
    r.now += r.tf_ms
    with pytest.raises(RuntimeError, match="behind the closed bar probe"):
        r.step()
    r.engine.on_bar_close.assert_not_called()


@pytest.mark.parametrize("failure_site", ["window", "features"])
def test_preparation_failure_still_manages_existing_exposure(runner, monkeypatch, failure_site):
    r = runner
    r.broker.pending.return_value = [SimpleNamespace(id="pending", ts=r.now - 10000, expires_ts=r.now)]
    if failure_site == "window":
        r._bars = Mock(side_effect=RuntimeError("preparation failure"))
    else:
        monkeypatch.setattr(live, "compute_features", Mock(side_effect=RuntimeError("preparation failure")))
    with pytest.raises(RuntimeError, match="preparation failure"):
        r.step()
    r.broker.sync.assert_called_once_with(r.engine)
    r.broker.cancel.assert_called_once_with("pending", "expired")
    r.engine.on_bar_close.assert_not_called()


def test_failed_poll_preserves_last_success_health(runner):
    r = runner
    r.last_success_ts = r.now - 10000
    r.mt5.rates = None
    r.run(once=True)
    health = json.loads(r.paths["health"].read_text())
    assert health["last_success_ts"] == r.now - 10000
    assert health["errors"] == 1
    assert "probe returned no bars" in health["last_error"]
