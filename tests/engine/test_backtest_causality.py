"""Offline regressions for execution-time information and minute coverage."""
from types import SimpleNamespace

import numpy as np
import pytest

from pa_engine.config import Params, with_overrides
from pa_engine.core.types import Leg, Position, Signal
from pa_engine.exec.rules import ratchet_sl_scaled
from pa_engine.exec.sim_broker import SimBroker
from pa_engine.features.compute import compute_features
from tests.engine.helpers import T0, frame


def _params():
    return with_overrides(Params(version="causality"), {
        "costs.default_spread": 0.0, "costs.slippage_atr": 0.0,
        "exits.trail_gap_atr_scale": 10, "exits.post_trail_gap": 0.5,
        "exits.trail_min_step": 0.0,
    })


def _runner(side=1):
    sig = Signal(id="s", setup="test", side=side, entry_type="market",
                 entry=100.0, stop=100.0 - side * 2, tp1=100.0 + side * 2,
                 tp_remote=100.0 + side * 100, ts=T0, expires_ts=T0 + 900_000)
    return Position(id="p", signal=sig, side=side, fill_price=100.0,
                    fill_idx=0, fill_ts=T0, sl=sig.stop, init_sl=sig.stop,
                    legs=[Leg(frac=1.0, tp=sig.tp_remote)], tp1_done=True,
                    best=100.0, worst=100.0)


@pytest.mark.parametrize("side", [1, -1])
def test_future_minutes_do_not_change_earlier_stop_decisions(side):
    p = _params()
    histories = []
    atrs = []
    for future_range in (0.2, 50.0):
        rows = [(103.0, 103.2, 102.8, 103.0)] * 15
        rows[10] = (103.0, 103.0 + future_range, 103.0 - future_range, 103.0)
        if side == -1:
            rows = [(200-o, 200-l, 200-h, 200-c) for o, h, l, c in rows]
        m1 = frame(rows, tf_ms=60_000, t0=T0 + 20 * 900_000)
        current = (rows[0][0], max(r[1] for r in rows),
                   min(r[2] for r in rows), rows[-1][3])
        bars = frame([(100, 101, 99, 100)] * 20 + [current])
        f = compute_features(bars, p.features, p.regime)
        atrs.append(f.atr[20])
        broker = SimBroker(p, bars, f, m1)
        pos = _runner(side)
        broker._positions[pos.id] = pos
        history = []
        step = broker._step_position

        def record(position, sub, i, slip, *, fresh):
            step(position, sub, i, slip, fresh=fresh)
            history.append(position.sl)

        broker._step_position = record
        broker.process_bar(20)
        assert broker.m1_bars_used == 1
        histories.append(history[:10])
    assert atrs[0] != atrs[1]  # the future minute really changes current M15 ATR
    assert len(histories[0]) == len(histories[1]) == 10
    assert histories[0] == pytest.approx(histories[1])
    assert histories[0][0] == pytest.approx(100.0 + side * 2.2)


@pytest.mark.parametrize("m1_present", [False, True])
@pytest.mark.parametrize("side", [1, -1])
def test_intrabar_scale_uses_previous_close(m1_present, side):
    p = _params()
    bars = frame([(100, 101, 99, 100)] * 3)
    row = (103, 103.2, 102.8, 103) if side == 1 else (97, 97.2, 96.8, 97)
    bars.open[2], bars.high[2], bars.low[2], bars.close[2] = row
    m1 = frame([row] * 15, tf_ms=60_000, t0=int(bars.ts[2])) if m1_present else None
    stops = []
    for current_atr in (0.01, 1000.0):
        f = SimpleNamespace(atr=np.array([1.0, 1.2, current_atr]))
        broker = SimBroker(p, bars, f, m1)
        pos = _runner(side)
        broker._positions[pos.id] = pos
        broker.process_bar(2)
        assert broker.positions()
        stops.append(pos.sl)
    assert stops == pytest.approx([100 + side * 2.0] * 2)


@pytest.mark.parametrize("i", [0, 2])
@pytest.mark.parametrize("m1_present", [False, True])
def test_sim_broker_passes_exact_last_closed_index(monkeypatch, i, m1_present):
    p = _params()
    bars = frame([(103, 103.2, 102.8, 103)] * 3)
    m1 = frame([(103, 103.2, 102.8, 103)] * 15, tf_ms=60_000,
               t0=int(bars.ts[i])) if m1_present else None
    broker = SimBroker(p, bars, SimpleNamespace(atr=np.ones(3)), m1)
    pos = _runner()
    broker._positions[pos.id] = pos
    indices = []

    def capture(position, ex, features, closed_idx):
        indices.append(closed_idx)
        return None

    monkeypatch.setattr("pa_engine.exec.rules.ratchet_sl_scaled", capture)
    broker.process_bar(i)
    assert indices == [i - 1] * (15 if m1_present else 1)


@pytest.mark.parametrize("i", [-1, 0, 3])
def test_scaled_rule_missing_closed_history_is_neutral(i):
    p = _params()
    pos = _runner()
    pos.best = 103.2
    f = SimpleNamespace(atr=np.array([1.0, 2.0, 1000.0]))
    assert ratchet_sl_scaled(pos, p.exits, f, i) == pytest.approx(102.2)


@pytest.mark.parametrize("kind", ["half", "missing_first", "missing_middle",
                                    "missing_last", "duplicate", "extra_duplicate",
                                    "unordered", "off_grid", "wrong_tf", "empty", "none"])
def test_invalid_minute_grid_falls_back_without_skipping_stop(kind):
    p = _params()
    bars = frame([(100, 101, 97, 100)])
    m1 = frame([(100, 100.5, 99.5, 100)] * 15, tf_ms=60_000)
    if kind == "half":
        m1 = m1.slice(0, 7)
    elif kind.startswith("missing_"):
        k = {"missing_first": 0, "missing_middle": 7, "missing_last": 14}[kind]
        indices = np.delete(np.arange(15), k)
        for name in ("ts", "open", "high", "low", "close", "volume", "spread"):
            setattr(m1, name, getattr(m1, name)[indices])
    elif kind == "duplicate":
        m1.ts[7] = m1.ts[6]
    elif kind == "extra_duplicate":
        for name in ("ts", "open", "high", "low", "close", "volume", "spread"):
            setattr(m1, name, np.insert(getattr(m1, name), 7, getattr(m1, name)[6]))
    elif kind == "unordered":
        m1.ts[[6, 7]] = m1.ts[[7, 6]]
    elif kind == "off_grid":
        m1.ts[7] += 1
    elif kind == "wrong_tf":
        m1.tf_ms = 30_000
    elif kind == "empty":
        m1 = m1.slice(0, 0)
    elif kind == "none":
        m1 = None
    broker = SimBroker(p, bars, SimpleNamespace(atr=np.ones(1)), m1)
    subs = broker._subs(0)
    assert len(subs) == 1 and subs[0].low == 97
    pos = _runner()
    broker._positions[pos.id] = pos
    broker.process_bar(0)
    assert broker.m1_bars_used == 0
    assert not broker.positions()
    assert broker.trades[0].exit_price == 98


def test_complete_minute_grid_uses_only_half_open_execution_interval():
    p = _params()
    bars = frame([(100, 101, 97, 100)])
    m1 = frame([(100, 100.5, 99.5, 100)] * 17, tf_ms=60_000, t0=T0 - 60_000)
    m1.low[0] = m1.low[-1] = 90
    broker = SimBroker(p, bars, SimpleNamespace(atr=np.ones(1)), m1)
    subs = broker._subs(0)
    assert len(subs) == 15
    assert all(sub.low == 99.5 for sub in subs)
    assert broker.m1_bars_used == 1
