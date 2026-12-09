import numpy as np

from pa_engine.config import Params, with_overrides
from pa_engine.core.types import Signal, Trade
from pa_engine.data.store import SymbolSpec
from pa_engine.engine.core import Engine
from pa_engine.exec.sim_broker import SimBroker
from pa_engine.features.compute import compute_features
from pa_engine.risk.guard import DayBook, block_reason
from pa_engine.setups.base import Ctx
from pa_engine.setups.htf_filter import WeeklyTrendFilter

from tests.engine.helpers import T0, frame

MONEY = {"risk.risk_basis": "money", "risk.max_risk_overshoot_ratio": 1.5}
ROWS = [(100, 100.5, 99.5, 100), (100, 101.5, 100, 101.2), (101.2, 103.5, 101, 103), (103, 103.2, 100.5, 100.8)]


def _setup(rows, equity, **over):
    p = with_overrides(Params(version="t"), {"costs.slippage_atr": 0.0, "session.flat_at": None, **over})
    bars = frame(rows, spread=0.0)
    f = compute_features(bars, p.features, p.regime)
    broker = SimBroker(p, bars, f, spec=SymbolSpec("XAUUSD"), equity=equity)
    eng = Engine(p, broker)
    broker.engine = eng
    return eng, broker


def _long(sid="s1", entry=101.0, stop=99.0) -> Signal:
    risk = entry - stop
    return Signal(id=sid, setup="t", side=1, entry_type="stop", entry=entry, stop=stop,
                  tp1=entry + risk, tp_remote=entry + 3 * risk, ts=T0 + 900_000, expires_ts=T0 + 4 * 900_000)


def test_guard_counts_the_new_orders_real_size():
    rp = with_overrides(Params(version="t"), MONEY).risk
    assert block_reason(rp, DayBook(), open_risk_r=1.4, open_count=1, new_risk_r=1.4) is None
    assert block_reason(rp, DayBook(), open_risk_r=2.8, open_count=2, new_risk_r=1.4) == "total_risk_limit"
    assert block_reason(rp, DayBook(), open_risk_r=1.9, open_count=2) is None  # default 1R, old behaviour


def test_quote_stores_units_and_rejects_min_lot_overshoot():
    eng, b = _setup(ROWS, equity=250.0, **MONEY)
    sig = _long()
    assert eng._admit(sig)
    # 250 x 1% / (2 x 100) -> 0.01 lot = 0.8% of equity; 0.02 would be 1.6% > 1.5% cap, so no TP1 split.
    assert sig.meta["lots"] == 0.01 and sig.meta["partial_lots"] == 0.0
    assert np.isclose(sig.meta["risk_units"], 0.8)
    eng, b = _setup(ROWS, equity=100.0, **MONEY)  # 0.01 lot = 2% > 1.5%
    assert not eng._admit(_long())
    assert eng.log.events[-1]["reason"] == "min_lot_overshoot"


def test_r_basis_ignores_sizing():
    eng, b = _setup(ROWS, equity=100.0)
    sig = _long()
    assert eng._admit(sig) and "risk_units" not in sig.meta


def test_unsplit_order_runs_whole_but_still_moves_to_breakeven():
    eng, b = _setup(ROWS, equity=250.0, **MONEY)
    sig = _long()
    assert eng._admit(sig)
    b.place(sig)
    for i in range(1, 4):
        b.process_bar(i)
    t = b.trades[0]
    # Nominal 50/50 would book +0.5R; live closes nothing at TP1 and the whole order exits at BE.
    assert t.exit_reason == "tp1+be" and np.isclose(t.r, 0.0)
    assert t.meta["legs"][0]["frac"] == 0.0


def test_split_order_books_partial_and_equity():
    eng, b = _setup(ROWS, equity=2600.0, **MONEY)
    sig = _long()
    assert eng._admit(sig)
    b.place(sig)
    for i in range(1, 4):
        b.process_bar(i)
    t = b.trades[0]
    frac = 0.06 / 0.13  # 0.13 lots, partial floor(0.065) = 0.06
    assert np.isclose(t.r, frac * 1.0)
    assert np.isclose(b.equity, 2600.0 + 0.06 * 2.0 * 100)


def test_daily_book_records_r_times_units():
    eng, _ = _setup(ROWS, equity=2600.0, **MONEY)
    tr = Trade(trade_id="x", signal_id="x", setup="t", side=1, signal_ts=T0, entry_ts=T0, exit_ts=T0 + 900_000,
               entry=101, init_sl=99, exit_price=99, r=-1.0, mae_r=-1, mfe_r=0, bars_held=1, exit_reason="sl",
               regime="", zone_id=None, meta={"risk_units": 1.9})
    eng.on_trade_closed(tr)
    assert np.isclose(eng.book.realized_r, -1.9)


def test_open_risk_weights_pending_by_units():
    eng, b = _setup(ROWS, equity=2600.0, **MONEY)
    s1, s2 = _long("a"), _long("b")
    s1.meta["risk_units"], s2.meta["risk_units"] = 1.5, 1.2
    b.place(s1)
    b.place(s2)
    assert np.isclose(eng.open_risk_r(), 2.7)


def test_weekly_gate_blocks_when_slope_unknown():
    p = with_overrides(Params(version="t"), {"big_cycle.htf_enabled": True, "big_cycle.htf_setups": ["t"]})
    bars = frame(ROWS, spread=0.0)
    f = compute_features(bars, p.features, p.regime)
    assert WeeklyTrendFilter(p)(_long(), Ctx(bars=bars, f=f, p=p), 3) == "htf_no_slope"
