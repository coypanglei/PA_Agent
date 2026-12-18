# -*- coding: utf-8 -*-
"""Robustness: parameter plateau for the winning gate combo, alternative combos, and other symbols."""
from __future__ import annotations
import json, os, sys, time

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, backtest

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
    ds = DataSet.load(p0.symbol, use_m1=True, timeframe=p0.timeframe)
    period = "2009-01-01..2026-12-10"
    base = stats(run(ds, p0, period))
    out = {"base": base, "plateau": [], "alt_combos": [], "symbols": {}}

    # parameter plateau: lookback, swing_n, tol_atr
    for lb in (30, 45, 60, 80, 100):
        for sw in (2, 3):
            for tol in (0.4, 0.5, 0.7):
                p = with_overrides(p0, {"pattern_gate.enabled": True, "pattern_gate.block": CAND,
                                        "pattern_gate.lookback": lb, "pattern_gate.swing_n": sw,
                                        "pattern_gate.tol_atr": tol})
                s = stats(run(ds, p, period))
                s.update({"lookback": lb, "swing_n": sw, "tol_atr": tol,
                          "delta_r": round(s.get("total_r", 0) - base.get("total_r", 0), 2)})
                out["plateau"].append(s)
        print("plateau lookback", lb, "done", flush=True)

    # alternative combos (same rules, different statuses)
    combos = [
        ["R-DT-01:not_applicable+R-WG-01:satisfied"],
        ["R-DT-01:not_applicable+R-WG-01:satisfied:short"],
        ["R-DT-01:not_applicable+R-WG-01:satisfied:long"],
        ["R-DT-01:not_applicable"],
        ["R-DT-05:not_applicable+R-WG-01:satisfied"],
        ["R-DB-01:not_applicable+R-WG-01:satisfied"],
        ["R-DT-01:not_applicable+R-WG-01:satisfied+F:R-BO-01:violated"],
    ]
    for c in combos:
        p = with_overrides(p0, {"pattern_gate.enabled": True, "pattern_gate.block": c})
        s = stats(run(ds, p, period))
        s.update({"block": c, "delta_r": round(s.get("total_r", 0) - base.get("total_r", 0), 2)})
        out["alt_combos"].append(s)
        print("combo", c, s, flush=True)

    # other symbols (XAUUSD-only data is what we have for v064; try symbols present)
    for sym in ("NAS100", "US500", "XAGUSD"):
        try:
            p = load_params("v064").model_copy(update={"symbol": sym})
            d2 = DataSet.load(sym, use_m1=False, timeframe="M15")
            # baseline on same symbol
            b = stats(run(d2, p, period))
            pg = with_overrides(p, {"pattern_gate.enabled": True, "pattern_gate.block": CAND})
            g = stats(run(d2, pg, period))
            out["symbols"][sym] = {"base": b, "gate": g,
                                   "delta_r": round(g.get("total_r", 0) - b.get("total_r", 0), 2)}
            print("symbol", sym, out["symbols"][sym], flush=True)
        except Exception as e:
            out["symbols"][sym] = {"error": str(e)[:200]}
            print("symbol", sym, "ERR", str(e)[:150], flush=True)
    json.dump(out, open(os.path.join(ROOT, "_pattern_gate_robustness.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=str)

if __name__ == "__main__":
    main()
