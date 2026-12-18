# -*- coding: utf-8 -*-
"""Follow-up: what does the candidate gate block, and is the gain stable across periods?"""
from __future__ import annotations
import json, os, sys, time

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.registry import period_bounds
from pa_engine.llm.bundle import build_llm

CAND = ["R-DT-01:not_applicable+R-WG-01:satisfied"]

def run_period(ds, p, period):
    a, b = period_bounds(period)
    b = min(b, 1795564800000 + 10**12)
    b = min(b, int(ds.bars.ts[-1]) + 1)
    bundle = build_llm(p)
    res = run_backtest(p, ds.bars, start_ms=a, end_ms=b, m1=ds.m1,
                       features=ds.features(p), filters=bundle.filters, tp1_hook=bundle.tp1_hook,
                       keep_events=True)
    return res

def stats(res):
    tr = res.trades
    if len(tr) == 0:
        return {"n": 0, "total_r": 0.0, "exp": None}
    r = tr["r"].to_numpy()
    return {"n": int(len(r)), "total_r": round(float(r.sum()), 2), "exp": round(float(r.mean()), 3),
            "win": round(float((r > 0).mean()), 3)}

def main():
    out = {}
    # full-history composition of blocked trades
    p0 = load_params("v064")
    p1 = with_overrides(p0, {"pattern_gate.enabled": True, "pattern_gate.block": CAND})
    ds = DataSet.load(p0.symbol, use_m1=True, timeframe=p0.timeframe)
    for label, p in (("base", p0), ("gate", p1)):
        res = run_period(ds, p, "2009-01-01..2026-12-10")
        out[label] = {"stats": stats(res)}
        if label == "gate":
            vetoes = [e for e in res.events if e.get("type") == "veto" and str(e.get("reason", "")).startswith("pattern_rule")]
            out["gate"]["veto_n"] = len(vetoes)
            out["gate"]["veto_setups"] = {}
            for e in vetoes:
                s = e.get("setup", "?")
                out["gate"]["veto_setups"][s] = out["gate"]["veto_setups"].get(s, 0) + 1
        print(label, out[label]["stats"], flush=True)
    # period split
    for label, period in (("early", "2009-01-01..2023-12-31"), ("late", "2024-01-01..2026-12-10")):
        for tag, p in (("base", p0), ("gate", p1)):
            res = run_period(ds, p, period)
            out.setdefault(label, {})[tag] = stats(res)
            print(label, tag, stats(res), flush=True)
    out["cand"] = CAND
    json.dump(out, open(os.path.join(ROOT, "_pattern_gate_followup.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=str)

if __name__ == "__main__":
    main()
