# -*- coding: utf-8 -*-
"""Bootstrap: is the gate's blocked-trade set significantly negative?
Also week-level paired bootstrap of gate vs baseline total R."""
from __future__ import annotations
import json, os, sys
import numpy as np
import pandas as pd

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, backtest

CAND = ["R-DT-01:not_applicable+R-WG-01:satisfied"]

def stats(res):
    tr = res.trades
    r = tr["r"].to_numpy() if len(tr) else np.array([])
    return r

def main():
    p0 = load_params("v064")
    p1 = with_overrides(p0, {"pattern_gate.enabled": True, "pattern_gate.block": CAND})
    ds = DataSet.load(p0.symbol, use_m1=True, timeframe=p0.timeframe)
    period = "2009-01-01..2026-12-10"
    b = backtest(ds, p0, period, save=False)[0]
    g = backtest(ds, p1, period, save=False)[0]
    rb = stats(b); rg = stats(g)
    # blocked = baseline trades not in gate
    bt = b.trades; gt = g.trades
    blocked = bt[~bt["signal_id"].isin(set(gt["signal_id"]))]["r"].to_numpy()
    n = len(blocked)
    rng = np.random.default_rng(42)
    # bootstrap mean of blocked
    means = np.array([blocked[rng.integers(0, n, n)].mean() for _ in range(20000)])
    p_le0 = float((means >= 0).mean())
    print("blocked n", n, "sum", round(blocked.sum(), 2), "mean", round(blocked.mean(), 3))
    print("bootstrap mean 95% CI", round(np.percentile(means, 2.5), 3), round(np.percentile(means, 97.5), 3), "P(mean>=0)", round(p_le0, 3))
    # week-level paired bootstrap: total R per week, gate - base
    b2 = b.trades.copy(); g2 = g.trades.copy()
    for d in (b2, g2):
        d["week"] = (d["exit_ts"].astype("int64") // (7 * 86400 * 1000))
    bw = b2.groupby("week")["r"].sum(); gw = g2.groupby("week")["r"].sum()
    diff = (gw.reindex(bw.index).fillna(0) - bw).to_numpy()
    nw = len(diff)
    wmeans = np.array([diff[rng.integers(0, nw, nw)].mean() for _ in range(20000)])
    print("weeks", nw, "delta mean/week", round(diff.mean(), 4), "P(<=0)", round(float((wmeans <= 0).mean()), 3),
          "CI", round(np.percentile(wmeans, 2.5), 4), round(np.percentile(wmeans, 97.5), 4))
    out = {"blocked_n": int(n), "blocked_sum": round(float(blocked.sum()), 2),
           "blocked_mean": round(float(blocked.mean()), 3),
           "blocked_ci": [round(float(np.percentile(means, 2.5)), 3), round(float(np.percentile(means, 97.5)), 3)],
           "blocked_p_ge0": round(p_le0, 3),
           "weeks": int(nw), "delta_r_per_week": round(float(diff.mean()), 4),
           "week_p_le0": round(float((wmeans <= 0).mean()), 3),
           "week_ci": [round(float(np.percentile(wmeans, 2.5)), 4), round(float(np.percentile(wmeans, 97.5)), 4)]}
    json.dump(out, open(os.path.join(ROOT, "_pattern_gate_bootstrap.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
