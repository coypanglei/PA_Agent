import numpy as np

from pa_engine.config import Params, with_overrides
from pa_engine.core.types import Signal
from pa_engine.engine.core import Engine
from pa_engine.exec.sim_broker import SimBroker
from pa_engine.features.compute import compute_features

from tests.engine.helpers import T0, frame


def _setup(rows, **over):
    p = with_overrides(Params(version="t"), {"costs.slippage_atr": 0.0, "session.flat_at": None, **over})
    bars = frame(rows, spread=0.0)
    f = compute_features(bars, p.features, p.regime)
    broker = SimBroker(p, bars, f)
    eng = Engine(p, broker)
    broker.engine = eng
    return p, bars, broker


def _long(entry=101.0, stop=99.0, expires=3) -> Signal:
    risk = entry - stop
    return Signal(id="s1", setup="t", side=1, entry_type="stop", entry=entry, stop=stop,
                  tp1=entry + risk, tp_remote=entry + 3 * risk, ts=T0 + 900_000, expires_ts=T0 + (expires + 1) * 900_000)


def test_stop_entry_then_tp1_then_breakeven():
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 103.5, 101, 103), (103, 103.2, 100.5, 100.8)]
    _, _, b = _setup(rows)
    b.place(_long())
    for i in range(1, 4):
        b.process_bar(i)
    assert len(b.trades) == 1
    t = b.trades[0]
    # half at +1R (103), half back at breakeven (101) -> +0.5R
    assert t.exit_reason == "tp1+be"
    assert np.isclose(t.r, 0.5)


def test_fill_bar_checks_stop_but_not_target():
    # Bar 1 fills at 101, touches both target 103 and stop 99: worst case -> stopped.
    rows = [(100, 100.5, 99.5, 100), (100, 104, 98.5, 100)]
    _, _, b = _setup(rows)
    b.place(_long())
    b.process_bar(1)
    assert b.trades[0].exit_reason == "sl"
    assert np.isclose(b.trades[0].r, -1.0)


def test_same_bar_stop_and_target_stop_wins():
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 104, 98, 100)]
    _, _, b = _setup(rows)
    b.place(_long())
    b.process_bar(1)
    b.process_bar(2)
    assert b.trades[0].exit_reason == "sl"


def test_gap_through_stop_fills_at_open():
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (98, 98.5, 97, 97.5)]
    _, _, b = _setup(rows)
    b.place(_long())
    b.process_bar(1)
    b.process_bar(2)
    assert np.isclose(b.trades[0].exit_price, 98.0)
    assert np.isclose(b.trades[0].r, -1.5)


def test_spread_applies_to_short_stop():
    rows = [(100, 100.5, 99.5, 100), (100, 100.2, 98.5, 99), (99, 100.95, 98.9, 100.5)]
    p, bars, b = _setup(rows)
    bars.spread[:] = 0.1
    sig = Signal(id="s", setup="t", side=-1, entry_type="stop", entry=99.0, stop=101.0, tp1=97.0, tp_remote=93.0,
                 ts=T0 + 900_000, expires_ts=T0 + 4 * 900_000)
    b.place(sig)
    b.process_bar(1)
    b.process_bar(2)  # bid high 100.95 + spread 0.1 = ask 101.05 >= stop 101
    assert b.trades[0].exit_reason == "sl"


def test_pre_tp1_breakeven_after_half_way():
    # Fill at 101 (risk 2, TP1 103); bar 2 runs to 102.2 (60% of the way), bar 3 falls through 101.
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 102.2, 101.1, 102), (102, 102.1, 98, 98.5)]
    _, _, b = _setup(rows, **{"exits.pre_be": "progress", "exits.pre_be_trigger": 0.5})
    b.place(_long())
    for i in range(1, 4):
        b.process_bar(i)
    t = b.trades[0]
    assert t.exit_reason == "pre_be" and np.isclose(t.r, 0.0)
    _, _, b = _setup(rows, **{"exits.pre_be": "progress", "exits.pre_be_trigger": 0.8})  # 60% < 80%: full stop
    b.place(_long())
    for i in range(1, 4):
        b.process_bar(i)
    assert b.trades[0].exit_reason == "sl" and np.isclose(b.trades[0].r, -1.0)


def test_pre_tp1_ratchet_follows_best():
    # Armed at 20% of entry->TP1 (0.4); bar 2 best 102.2 -> stop 102.2 - 0.2*2 = 101.8; bar 3 reverses.
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 102.2, 101.1, 102), (102, 102.1, 98, 98.5)]
    _, _, b = _setup(rows, **{"exits.pre_be": "progress", "exits.pre_be_trigger": 0.2, "exits.pre_trail_gap": 0.2})
    b.place(_long())
    for i in range(1, 4):
        b.process_bar(i)
    t = b.trades[0]
    assert t.exit_reason == "pre_be" and np.isclose(t.exit_price, 101.8) and np.isclose(t.r, 0.4)


def test_post_tp1_ratchet_starts_at_half_and_rises():
    # TP1 103 on bar 2 (stop -> BE 101); bar 3 best 104.5 -> stop 104.5 - 0.5*2 = 103.5; bar 4 reverses.
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 103.5, 101, 103),
            (103, 104.5, 103, 104.4), (104.4, 104.5, 102, 102.5)]
    _, _, b = _setup(rows, **{"exits.post_trail_gap": 0.5, "exits.trail": "none"})
    b.place(_long())
    for i in range(1, 5):
        b.process_bar(i)
    t = b.trades[0]
    assert t.exit_reason == "tp1+trail" and np.isclose(t.r, 0.5 * 1 + 0.5 * 2.5 / 2)


def test_pre_tp1_trigger_bar_reversal_is_worst_case():
    # Trigger and reversal inside the same bar: protection only counts from the next bar -> full stop.
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 102.5, 98, 98.5)]
    _, _, b = _setup(rows, **{"exits.pre_be": "r", "exits.pre_be_trigger": 0.5})
    b.place(_long())
    b.process_bar(1)
    b.process_bar(2)
    assert b.trades[0].exit_reason == "sl"


def test_pending_not_filled_after_expiry():
    rows = [(100, 100.5, 99.5, 100)] * 3 + [(100, 102, 100, 101.5)]
    _, _, b = _setup(rows)
    b.place(_long(expires=2))
    for i in range(1, 4):
        b.process_bar(i)
    assert not b.trades and not b.positions()


# ---- re-entry after a protective-stop washout ---------------------------------
RE = {"exits.pre_be": "progress", "exits.pre_be_trigger": 0.5, "reentry.enabled": True, "reentry.offset_r": 0.25}
# fill 101 (risk 2) -> 60% of the way -> stop to BE 101 -> washed out at 101 on bar 3
WASH = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 102.2, 101.1, 102), (102, 102.1, 100.8, 101.0)]


def _drive(rows, monkeypatch, **over):
    monkeypatch.setattr("pa_engine.engine.core.scan", lambda ctx, i: [])
    p, bars, b = _setup(rows, **over)
    b.place(_long())
    for i in range(1, len(rows)):
        b.process_bar(i)
        b.engine.on_bar_close(bars, b.f, i)
    return b


def test_reentry_after_pre_be_fills_better_with_same_stop(monkeypatch):
    rows = WASH + [(101, 101.2, 100.4, 100.9), (100.9, 101.0, 98.0, 98.5)]
    b = _drive(rows, monkeypatch, **RE)
    assert [t.exit_reason for t in b.trades] == ["pre_be", "sl"]
    re = b.trades[1]
    assert np.isclose(re.entry, 100.5) and np.isclose(re.init_sl, 99.0)
    assert re.meta["reentry_n"] == 1 and re.meta["reentry_of"] == "s1"
    assert np.isclose(re.meta["tp1"], 102.0)


def test_no_reentry_after_initial_stop_or_when_off(monkeypatch):
    rows = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 101.3, 98, 98.5), (98.5, 102, 98, 101)]
    b = _drive(rows, monkeypatch, **RE)
    assert [t.exit_reason for t in b.trades] == ["sl"] and not b.pending()
    b = _drive(WASH + [(101, 101.2, 100.4, 100.9)], monkeypatch, **{**RE, "reentry.enabled": False})
    assert len(b.trades) == 1 and not b.pending() and not b.positions()


def test_reentry_skipped_when_structural_stop_broken(monkeypatch):
    rows = WASH[:3] + [(102, 102.1, 98.8, 99.2), (99.2, 101, 99.1, 100.5)]
    b = _drive(rows, monkeypatch, **RE)
    assert [t.exit_reason for t in b.trades] == ["pre_be"] and not b.pending() and not b.positions()


def test_reentry_expires_unfilled(monkeypatch):
    rows = WASH + [(101, 101.8, 100.7, 101.5)] * 3
    b = _drive(rows, monkeypatch, **RE)
    assert len(b.trades) == 1 and not b.pending() and not b.positions()
    assert any(r == "expired" for _, r in b.cancelled)


def test_reentry_respects_max_count(monkeypatch):
    # Re-entry fills at 100.5 (risk 1.5, TP1 102), runs to 101.5 (67%) -> BE -> washed out again.
    second = [(101, 101.2, 100.2, 100.9), (100.9, 101.5, 100.6, 101.4), (101.4, 101.45, 100.45, 100.6),
              (100.6, 100.7, 100.0, 100.2), (100.2, 100.3, 99.8, 99.9)]
    b = _drive(WASH + second, monkeypatch, **RE)
    assert [t.exit_reason for t in b.trades] == ["pre_be", "pre_be"] and not b.pending() and not b.positions()
    b = _drive(WASH + second, monkeypatch, **{**RE, "reentry.max_count": 2})
    placed = [e["reentry_n"] for e in b.engine.log.events if e["kind"] == "placed"]
    assert placed == [1, 2]
    assert np.isclose(b.positions()[0].fill_price, 100.5 - 0.25 * 1.5, atol=0.01)
