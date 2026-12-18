"""Offline v064 diagnostic of one responsive low-vol balanced-range override.
Full-history results are in-sample only. No params or live state are modified.
"""
import json
from collections import Counter
from pathlib import Path
import sys
import datetime as dt
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pa_engine.backtest.api import DataSet, symbol_spec, money_config
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import simulate_money
from pa_engine.backtest.report import summarize
from pa_engine.backtest.money import money_metrics
from pa_engine.config import load_params
from pa_engine.llm.bundle import build_llm
from pa_engine.setups.downtrend_wide import DowntrendWideLongFilter

p = load_params("v064")
ds = DataSet.load("XAUUSD", use_m1=True)
f = ds.features(p)
spec = symbol_spec("XAUUSD")
start, end = 1230768000000, 1797379200000

def sloped_downtrend(gate, sig, ctx, i):
    if gate._htf._slope is None: gate._htf._build(ctx)
    value = gate._htf._slope[i]
    threshold = gate.slope_min_long if sig.side == 1 else gate.slope_min_short
    if threshold is None: threshold = p.big_cycle.htf_slope_min
    return value < float(threshold)

def mk_filters(candidate, counters):
    base = build_llm(p)
    wrapped = []
    class WeeklyWrapper:
        def __init__(self, inner): self.inner = inner
        def __call__(self, sig, ctx, i):
            year = dt.datetime.fromtimestamp(sig.ts/1000, dt.timezone.utc).year
            atr = float(ctx.f.atr[i])
            rank = float(ctx.f.vol_rank[i])
            balance = float(ctx.f.above_ema_frac[i])
            eligible = (candidate and sig.side == -1 and sig.setup in {"range_fade", "failed_breakout"}
                        and ctx.f.regime_name(i) == "range"
                        and atr < p.atr_floor.min_atr and rank >= p.atr_floor.or_vol_rank
                        and p.atr_floor.below_above_ema_min <= balance <= p.atr_floor.below_above_ema_max)
            if eligible and self.inner._htf._slope is None:
                self.inner._htf._build(ctx)
            weekly_slope = self.inner._htf._slope[i] if eligible else float("nan")
            if eligible and np.isfinite(weekly_slope) and weekly_slope < float(self.inner.slope_min_short or p.big_cycle.htf_slope_min):
                counters[(year, sig.setup, "low_vol_range_short_weekly_bypass")] += 1
                return None
            reason = self.inner(sig, ctx, i)
            if reason:
                counters[(year, sig.setup, reason)] += 1
            return reason
    class Tracker:
        def __init__(self, inner): self.inner = inner
        def __call__(self, sig, ctx, i):
            reason = self.inner(sig, ctx, i)
            if reason:
                year = dt.datetime.fromtimestamp(sig.ts/1000, dt.timezone.utc).year
                counters[(year, sig.setup, reason)] += 1
            return reason
    for gate in base.filters:
        if isinstance(gate, DowntrendWideLongFilter): wrapped.append(WeeklyWrapper(gate))
        else: wrapped.append(Tracker(gate))
    return wrapped, base.tp1_hook

out = {}
for name, candidate in (("v064_base", False), ("low_vol_balanced_weekly_bypass", True)):
    counts = Counter()
    filters, hook = mk_filters(candidate, counts)
    res = run_backtest(p, ds.bars, start_ms=start, end_ms=end, m1=ds.m1, features=f,
                       filters=filters, tp1_hook=hook, spec=spec, equity=3975.0, compound=True)
    summary = summarize(res)
    m = simulate_money(res.trades, spec, money_config(p, equity=3975.0))
    metrics = money_metrics(m, money_config(p, equity=3975.0), summary["period"]["weeks"])
    trades = res.trades.copy()
    if len(trades):
        trades["year"] = [dt.datetime.fromtimestamp(x/1000, dt.timezone.utc).year for x in trades.entry_ts]
        trades["low_atr"] = trades.f_atr < p.atr_floor.min_atr
        yearly = trades.groupby("year").agg(n=("r","size"), r=("r","sum"), exp=("r","mean"), low_atr=("low_atr","sum")).round(3).to_dict("index")
        periods = {}
        for label, lo, hi in (("pre_v062", 2009, 2020), ("2021_2023", 2021, 2023), ("2024_2025", 2024, 2025), ("2026", 2026, 2026)):
            g = trades[trades.year.between(lo, hi)]
            periods[label] = {"n": int(len(g)), "r": round(float(g.r.sum()),3), "exp": round(float(g.r.mean()),4) if len(g) else None}
        low_setup = trades[trades.low_atr].groupby("setup").agg(n=("r","size"), r=("r","sum"), exp=("r","mean")).round(3).to_dict("index")
    else: yearly, low_setup = {}, {}
    out[name] = {"overall": summary["overall"], "money": {"end_equity":metrics["end_equity"], "return_pct":metrics["return_pct"], "max_dd_pct":metrics["max_dd_pct"]},
                 "funnel":summary["funnel"], "m1_coverage":summary["m1_coverage"], "periods":periods, "years":yearly,
                 "low_atr_setup":low_setup,
                 "weekly_and_gate_vetoes":{f"{y}/{setup}/{reason}":n for (y,setup,reason),n in counts.items() if reason.startswith("dw_") or "weekly" in reason}}
print(json.dumps({"period":"2009-03..2026-12-16; in-sample diagnostic, NOT OOS", "candidate":"only allow bearish-week shorts on low-ATR (<3) range-regime range_fade/failed_breakout signals with vol_rank>=0.15 and above_ema_frac in [0.2,0.8]; keep wide-stop longs and every other gate", "results":out}, ensure_ascii=True, indent=2))
