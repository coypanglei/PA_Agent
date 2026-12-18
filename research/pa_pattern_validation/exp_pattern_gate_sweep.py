# -*- coding: utf-8 -*-
"""Evaluate pattern-gate candidate combos on the real engine (save=False)."""
from __future__ import annotations
import json, os, sys, time

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, backtest, money_config
from pa_engine.backtest.runner import run_backtest
from pa_engine.llm.bundle import build_llm

def metrics(res):
    tr = res.trades
    n = len(tr)
    r = tr["r"].to_numpy() if n else []
    return {"n": n, "total_r": round(float(sum(r)), 2), "exp": round(float(sum(r) / n), 3) if n else None,
            "win": round(float((r > 0).mean()), 3) if n else None,
            "max_dd_r": round(float(res.summary["overall"]["max_dd_r"]), 2) if hasattr(res, "summary") and isinstance(getattr(res, "summary", None), dict) else None}

def run(period, gate_block, enabled=True):
    p = load_params("v064")
    if enabled:
        p = with_overrides(p, {"pattern_gate.enabled": True, "pattern_gate.block": gate_block})
    ds = DataSet.load(p.symbol, use_m1=True, timeframe=p.timeframe)
    filters, tp1 = build_llm(p).filters, build_llm(p).tp1_hook
    t0 = time.time()
    res = run_backtest(p, ds.bars, start_ms=__import__("pa_engine.backtest.registry", fromlist=["period_bounds"]).period_bounds(period)[0],
                       end_ms=__import__("pa_engine.backtest.registry", fromlist=["period_bounds"]).period_bounds(period)[1],
                       m1=ds.m1, features=ds.features(p), filters=filters, tp1_hook=tp1)
    return res, round(time.time() - t0, 1)

def summarize(res):
    tr = res.trades
    if len(tr) == 0:
        return {"n": 0}
    r = tr["r"].to_numpy()
    return {"n": int(len(r)), "total_r": round(float(r.sum()), 2), "exp": round(float(r.mean()), 3),
            "win": round(float((r > 0).mean()), 3)}

def main():
    period = "2009-01-01..2026-12-10"
    base_res, dt = run(period, None, enabled=False)
    base = summarize(base_res)
    print("BASE", base, "time", dt, flush=True)
    cands = [
        ["R-DB-02:pending+R-BO-01:violated"],
        ["R-DT-01:not_applicable+R-WG-01:satisfied"],
        ["R-WG-01:satisfied"],
        ["R-DB-02:pending"],
        ["R-BT-01:pending"],
        ["R-DB-05:satisfied+R-WG-01:satisfied"],
        ["R-DB-02:pending:short"],
        ["R-WG-01:satisfied:long"],
    ]
    out = {"base": base, "candidates": []}
    for c in cands:
        try:
            res, dt = run(period, c, enabled=True)
            s = summarize(res)
            s["block"] = c; s["delta_r"] = round(s.get("total_r", 0) - base.get("total_r", 0), 2)
            out["candidates"].append(s)
            print("CAND", c, s, "time", dt, flush=True)
        except Exception as e:
            print("ERR", c, type(e).__name__, str(e)[:200], flush=True)
    json.dump(out, open(os.path.join(ROOT, "_pattern_gate_sweep.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
