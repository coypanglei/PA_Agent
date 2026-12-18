# -*- coding: utf-8 -*-
"""Correct harness: use api.backtest(save=False) so sizing matches the CLI exactly."""
from __future__ import annotations
import json, os, sys, time

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, backtest, money_config
from pa_engine.backtest.registry import period_bounds

CAND = ["R-DT-01:not_applicable+R-WG-01:satisfied"]

def stats(res):
    tr = res.trades
    if len(tr) == 0:
        return {"n": 0, "total_r": 0.0}
    r = tr["r"].to_numpy()
    return {"n": int(len(r)), "total_r": round(float(r.sum()), 2), "exp": round(float(r.mean()), 3),
            "win": round(float((r > 0).mean()), 3)}

def run(ds, p, period):
    return backtest(ds, p, period, save=False)[0]

def main():
    p0 = load_params("v064")
    p1 = with_overrides(p0, {"pattern_gate.enabled": True, "pattern_gate.block": CAND})
    ds = DataSet.load(p0.symbol, use_m1=True, timeframe=p0.timeframe)
    out = {"cand": CAND, "periods": {}}
    for label, period in (("full", "2009-01-01..2026-12-10"), ("early", "2009-01-01..2023-12-31"),
                          ("late", "2024-01-01..2026-12-10")):
        b = run(ds, p0, period); g = run(ds, p1, period)
        out["periods"][label] = {"base": stats(b), "gate": stats(g),
                                 "delta_r": round(stats(g).get("total_r", 0) - stats(b).get("total_r", 0), 2)}
        print(label, out["periods"][label], flush=True)
        if label == "full":
            bt = b.trades; gt = g.trades
            # blocked trades = in base but not in gate (by signal_id)
            blocked = bt[~bt["signal_id"].isin(set(gt["signal_id"]))]
            out["blocked"] = {"n": len(blocked),
                              "total_r": round(float(blocked["r"].sum()), 2) if len(blocked) else 0.0,
                              "exp": round(float(blocked["r"].mean()), 3) if len(blocked) else None,
                              "by_setup": blocked.groupby("setup")["r"].agg(["count", "sum"]).to_dict("index") if len(blocked) else {}}
            print("blocked", out["blocked"], flush=True)
    json.dump(out, open(os.path.join(ROOT, "_pattern_gate_verified.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=str)

if __name__ == "__main__":
    main()
