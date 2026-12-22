"""Course-rule entry filters for v038/v062 (E05/E07-E14/E19).

Each filter is an Engine SignalFilter (sig, ctx, i) -> veto reason or None, using only
closed bars up to the signal bar. Read-only on params: filters are passed to
run_backtest, never written to a params file.

Rules (from the notes):
  R1 range thirds (E08): in a trading range, only fade from the outer third of the
     recent 20-bar range (measured by the signal-bar extreme, not the close).
  R2 failed breakout follow/reclaim (E10-E12): reject failed_breakout signals whose
     outside closes had no with-break body (the "second bar confirms" idea), or whose
     pierce was into the larger 60-bar extreme (a real breakout test, E13).
  R3 second entry (E19): counter-trend reversal signals only on the second attempt.
  R4 breakout retest / trend continuation: enable breakout_retest or trend_pullback
     (via params override, not a filter).

Usage: python research/pa_course_attr/course_filters.py [v038|v062] [period]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pa_engine.backtest.api import DataSet, money_config, symbol_spec  # noqa: E402
from pa_engine.backtest.money import money_metrics, simulate_money  # noqa: E402
from pa_engine.backtest.registry import period_bounds  # noqa: E402
from pa_engine.backtest.report import summarize  # noqa: E402
from pa_engine.backtest.runner import run_backtest  # noqa: E402
from pa_engine.config import apply_cli_overrides, load_params  # noqa: E402
from pa_engine.llm.bundle import build_filters  # noqa: E402


def third(pos: float, side: int) -> str:
    if not np.isfinite(pos):
        return "unknown"
    own = pos if side == -1 else 1.0 - pos
    if own >= 2 / 3:
        return "edge_third"
    if own >= 1 / 3:
        return "middle_third"
    return "wrong_third"


def range_pos(bars, i: int, n: int, price: float) -> float:
    lo_i = max(0, i - n + 1)
    hi, lo = float(bars.high[lo_i:i + 1].max()), float(bars.low[lo_i:i + 1].min())
    return (price - lo) / (hi - lo) if hi > lo else float("nan")


def signal_extreme(bars, sig, i: int) -> float:
    return float(bars.high[i]) if sig.side == -1 else float(bars.low[i])


class ThirdFilter:
    """E08: fade only from the outer third of the 20-bar range (by signal extreme)."""

    def __init__(self, lookback: int = 20, allow_middle: bool = False, setups=("range_fade",)):
        self.lookback = lookback
        self.allow_middle = allow_middle
        self.setups = set(setups)

    def __call__(self, sig, ctx, i):
        if sig.setup not in self.setups:
            return None
        pos = range_pos(ctx.bars, i, self.lookback, signal_extreme(ctx.bars, sig, i))
        t = third(pos, sig.side)
        if t == "edge_third":
            return None
        if t == "middle_third" and self.allow_middle:
            return None
        return "course_third_" + t


class FollowFilter:
    """E10-E12: a failed breakout needs a with-break body among the outside closes."""

    def __init__(self, min_outside: int = 2):
        self.min_outside = min_outside

    def __call__(self, sig, ctx, i):
        if sig.setup != "failed_breakout":
            return None
        b, f = ctx.bars, ctx.f
        k = ctx.p.setups.failed_breakout.max_bars
        if i - k < 0:
            return None
        z = next((z for z in ctx.zones(i) if z.id == sig.zone_id), None)
        if z is None:
            return None
        side = sig.side
        level = float(z.high if side == -1 else z.low)
        j = i - 1
        while j >= 0 and i - j <= 8 and side * (float(b.close[j]) - level) < 0:
            j -= 1
        start = j + 1
        outside = i - start
        if outside < self.min_outside:
            return "course_fb_short_episode"
        follow = any(side * (float(b.close[t]) - float(b.open[t])) < 0 for t in range(start + 1, i))
        if not follow:
            return "course_fb_no_follow"
        return None


class LargeExtremeFilter:
    """E13: do not fade a failed breakout whose pierce reached the 60-bar extreme."""

    def __init__(self, atr_mult: float = 0.5):
        self.atr_mult = atr_mult

    def __call__(self, sig, ctx, i):
        if sig.setup != "failed_breakout":
            return None
        b, f = ctx.bars, ctx.f
        z = next((z for z in ctx.zones(i) if z.id == sig.zone_id), None)
        if z is None:
            return None
        side = sig.side
        edge = float(z.high if side == -1 else z.low)
        lo_i = max(0, i - 59)
        extreme = float(b.high[lo_i:i + 1].max()) if side == -1 else float(b.low[lo_i:i + 1].min())
        if abs(extreme - edge) <= self.atr_mult * float(f.atr[i]):
            return "course_fb_large_extreme"
        return None


def metrics_for(res, p, equity=4000.0, split_ms=1751328000000):
    weeks = max((res.end_ms - res.start_ms) / (7 * 86_400_000), 1e-9)
    summary = summarize(res)
    cfg = money_config(p, equity=equity)
    m = simulate_money(res.trades, symbol_spec(p.symbol), cfg)
    mm = money_metrics(m, cfg, weeks)
    t = res.trades
    r = t["r"] if not t.empty else t.get("r", [])
    early = t[t.entry_ts < split_ms] if not t.empty else t
    late = t[t.entry_ts >= split_ms] if not t.empty else t
    return {
        "n": summary["overall"]["n"],
        "win": summary["overall"]["win_rate"],
        "total_r": summary["overall"]["total_r"],
        "exp_r": summary["overall"]["expectancy_r"],
        "max_dd_r": summary["overall"]["max_dd_r"],
        "ret": mm["return_pct"],
        "dd_pct": mm["max_dd_pct"],
        "early_r": round(float(early["r"].sum()), 2) if len(early) else 0.0,
        "late_r": round(float(late["r"].sum()), 2) if len(late) else 0.0,
        "early_n": int(len(early)), "late_n": int(len(late)),
    }


def main() -> int:
    version = sys.argv[1] if len(sys.argv) > 1 else "v038"
    period = sys.argv[2] if len(sys.argv) > 2 else "2009-03-15..2026-12-11"
    p = load_params(version)
    ds = DataSet.load(p.symbol, use_m1=True, timeframe=p.timeframe)
    base = build_filters(p)
    variants = {
        "base": base,
        "third20_edge": base + [ThirdFilter(20, allow_middle=False)],
        "third20_outer2": base + [ThirdFilter(20, allow_middle=True)],
        "follow": base + [FollowFilter()],
        "large_extreme": base + [LargeExtremeFilter()],
        "third20+follow": base + [ThirdFilter(20, allow_middle=False), FollowFilter()],
        "follow+large_extreme": base + [FollowFilter(), LargeExtremeFilter()],
    }
    out = {}
    for name, filters in variants.items():
        a, b = period_bounds(period)
        res = run_backtest(p, ds.bars, start_ms=a, end_ms=b, m1=ds.m1, features=ds.features(p),
                           filters=filters, spec=symbol_spec(p.symbol), equity=4000.0, compound=True)
        out[name] = metrics_for(res, p)
        print(name, json.dumps(out[name], ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
