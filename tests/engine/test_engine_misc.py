import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from pa_engine.backtest.compare import compare
from pa_engine.backtest.runner import run_backtest
from pa_engine.config import Params, load_params, parse_overrides, with_overrides
from pa_engine.data.server_time import ny_close_offset_hours_utc, server_ms_to_utc_ms
from pa_engine.data.store import SymbolSpec
from pa_engine.risk.guard import DayBook, block_reason
from pa_engine.risk.sizing import size_lots

from tests.engine.helpers import random_walk


def _ms(*a):
    return int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp() * 1000)


def test_params_v001_loads_and_rejects_typos():
    p = load_params("v001")
    assert p.version == "v001" and len(p.sha()) == 16
    with pytest.raises(Exception):
        Params.model_validate({"version": "x", "exits": {"tp1_rr": 1}})
    with pytest.raises(KeyError):
        with_overrides(p, {"exits.nope": 1})
    q = with_overrides(p, parse_overrides(["exits.tp1_r=1.5", "exits.trail=atr"]))
    assert q.exits.tp1_r == 1.5 and q.exits.trail == "atr" and q.sha() != p.sha()


def test_server_offset_rule():
    assert ny_close_offset_hours_utc(_ms(2026, 12, 4, 8)) == 2
    assert ny_close_offset_hours_utc(_ms(2026, 7, 1, 8)) == 3
    server = np.array([_ms(2026, 12, 4, 10), _ms(2026, 7, 1, 11)], dtype=np.int64)
    assert list(server_ms_to_utc_ms(server)) == [_ms(2026, 12, 4, 8), _ms(2026, 7, 1, 8)]


def test_guard_limits():
    rp = Params(version="t").risk
    book = DayBook()
    assert block_reason(rp, book, open_risk_r=0, open_count=0) is None
    assert block_reason(rp, book, open_risk_r=2.5, open_count=2) == "total_risk_limit"
    book.record(-1); book.record(-1); book.record(-1); book.record(-1)
    assert block_reason(rp, book, open_risk_r=0, open_count=0) == "daily_loss_limit"


def test_size_lots_one_order_with_tp1_partial():
    spec = SymbolSpec("XAUUSD")
    kw = dict(equity=2600, risk_pct=1.0, tp1_frac=0.5, max_overshoot=1.5)
    assert size_lots(spec, stop_distance=5.0, **kw) == (0.05, 0.02, None)
    assert size_lots(spec, stop_distance=10.0, **kw) == (0.02, 0.01, None)
    assert size_lots(spec, stop_distance=15.0, **kw) == (0.02, 0.01, None)  # bumped to 2 min lots (1.15%)
    assert size_lots(spec, stop_distance=30.0, **kw) == (0.01, 0.0, None)  # 0.02 would be 2.3%: no partial
    lots, partial, why = size_lots(spec, stop_distance=60.0, **kw)
    assert lots == 0 and why.startswith("min_lot_overshoot")
    assert size_lots(spec, stop_distance=5.0, **{**kw, "tp1_frac": 0.0}) == (0.05, 0.0, None)


def test_compare_verdicts():
    rng = np.random.default_rng(0)
    week = 7 * 86_400_000
    ts = np.arange(300) * week // 3
    a = pd.DataFrame({"signal_id": [f"a{i}" for i in range(300)], "exit_ts": ts, "r": rng.normal(0.0, 1, 300)})
    b = pd.DataFrame({"signal_id": [f"b{i}" for i in range(300)], "exit_ts": ts, "r": rng.normal(0.6, 1, 300)})
    c = compare(a, b, start_ms=0, end_ms=100 * week)
    assert c["verdict"] == "better"
    assert compare(b, a, start_ms=0, end_ms=100 * week)["verdict"] == "worse"
    assert compare(a.head(50), b.head(50), start_ms=0, end_ms=100 * week)["verdict"] == "inconclusive"


def test_backtest_runs_end_to_end_and_is_deterministic():
    bars = random_walk(3000, seed=11)
    p = with_overrides(Params(version="t"), {"session.flat_at": None, "session.entry_start": "00:00", "session.entry_end": "23:59"})
    r1 = run_backtest(p, bars, start_ms=int(bars.ts[0]), end_ms=int(bars.ts[-1]) + 1)
    r2 = run_backtest(p, bars, start_ms=int(bars.ts[0]), end_ms=int(bars.ts[-1]) + 1)
    assert r1.placed > 0
    assert list(r1.trades["signal_id"]) == list(r2.trades["signal_id"])
    assert np.allclose(r1.trades["r"], r2.trades["r"])
    assert (r1.trades["entry_ts"] > r1.trades["signal_ts"] - bars.tf_ms).all()


def test_min_stop_floor_widen_or_skip():
    from pa_engine.features.compute import compute_features
    from pa_engine.setups.base import Ctx, make_signal

    bars = random_walk(200, seed=3)
    for action, expect_none in (("widen", False), ("skip", True)):
        p = with_overrides(Params(version="t"), {"setups.min_stop_atr": 1.0, "setups.min_stop_action": action})
        f = compute_features(bars, p.features, p.regime)
        ctx = Ctx(bars=bars, f=f, p=p)
        i = 150
        entry = float(bars.close[i])
        sig = make_signal(ctx, setup="t", side=1, i=i, entry=entry, stop=entry - 0.1 * float(f.atr[i]))
        assert (sig is None) == expect_none
        if sig is not None:
            assert np.isclose(sig.risk, float(f.atr[i]), atol=0.02)


def test_usd_event_blackout_days():
    from pa_engine.data.event_calendar import blackout_ymd_set, clear_event_calendar_cache, is_blackout_day, local_ymd

    clear_event_calendar_cache()
    days = blackout_ymd_set(("nfp", "fomc", "cpi"))
    assert "2024-05-03" in days  # first Friday May 2024 = NFP
    assert "2024-05-01" in days and "2024-05-02" in days  # FOMC statement + next BJ day
    assert "2024-05-15" in days  # CPI
    # Beijing noon on NFP Friday
    ts = int(dt.datetime(2024, 5, 3, 4, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)  # 12:00 BJ
    assert local_ymd(ts, 8.0) == "2024-05-03"
    assert is_blackout_day(ts, ["nfp", "fomc", "cpi"], 8.0)
    assert not is_blackout_day(ts, [], 8.0)
    p = with_overrides(Params(version="event-test"), {
        "session.skip_events": ["nfp", "fomc", "cpi"], "session.tz_offset_hours": 8.0,
    })
    assert is_blackout_day(ts, p.session.skip_events, p.session.tz_offset_hours)
    enabled = with_overrides(p, {"session.skip_events": []})
    assert not is_blackout_day(ts, enabled.session.skip_events, enabled.session.tz_offset_hours)


def test_explicit_event_configuration_blocks_engine_scan(monkeypatch):
    from pa_engine.core.types import BarFrame
    from pa_engine.engine.core import Engine, EventLog
    from pa_engine.features.compute import compute_features

    # Put the final two bar closes at Beijing noon on the known NFP day.
    source = random_walk(302, seed=11)
    ts = _ms(2024, 5, 3, 4)
    bars = BarFrame(ts=ts - 301 * source.tf_ms + np.arange(302) * source.tf_ms,
                    open=source.open, high=source.high, low=source.low, close=source.close,
                    volume=source.volume, spread=source.spread, tf_ms=source.tf_ms, tick=source.tick)
    p = with_overrides(Params(version="event-test"), {
        "session.skip_events": ["nfp", "fomc", "cpi"], "session.tz_offset_hours": 8.0,
        "session.entry_start": "00:00", "session.entry_end": "23:59", "session.flat_at": None,
    })
    f = compute_features(bars, p.features, p.regime)

    class EmptyBroker:
        def pending(self):
            return []

        def positions(self):
            return []

    scans = []
    monkeypatch.setattr("pa_engine.engine.core.scan", lambda ctx, i: scans.append(i) or [])
    log = EventLog()
    engine = Engine(p, EmptyBroker(), log=log)
    engine.on_bar_close(bars, f, 300)
    engine.on_bar_close(bars, f, 301)
    assert scans == []
    assert len([e for e in log.events if e["kind"] == "event_blackout"]) == 1
    enabled = with_overrides(p, {"session.skip_events": []})
    Engine(enabled, EmptyBroker()).on_bar_close(bars, f, 300)
    assert scans == [300]
