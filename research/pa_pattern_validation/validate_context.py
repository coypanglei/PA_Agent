# -*- coding: utf-8 -*-
"""Second-stage validation: video claims about context and breakout tests.

C1  In an always-in trend, a small DT/DB is a flag (with-trend continuation), not a reversal.
    Test: after the neckline break of a DT/DB, does price move in the ORIGINAL trend
    direction over the next 20 bars?  Compare trend-aligned vs counter-trend events.
C2  Breakout test: after a close breakout of the prior 20-bar extreme, price returns to the
    level and then continues beyond it (the video's "breakout test then continue").
    Compare REAL vs VOL null.
C3  Measured move after a neckline break, with retest vs without.
"""
from __future__ import annotations
import json, os, sys
import numpy as np
import pandas as pd

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT)
sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

from pa_engine.features.patterns import detect_double_patterns, detect_breakout_tests
from pa_engine.features.compute import compute_features
from pa_engine.config import FeatureParams, RegimeParams
from pa_engine.core.types import BarFrame
from validate_patterns import load, features, vol_surrogate, REGIME_NAMES

HORIZON = 20


def forward_return(df, idx, direction, horizon=HORIZON):
    c = df["close"].to_numpy(float)
    n = len(c)
    if idx + horizon >= n:
        return None
    return float(c[idx + horizon] - c[idx]) * direction


def context_claim(df, f, events, horizon=HORIZON):
    """C1: after neckline break, does price continue in the original trend direction?"""
    rows = []
    for e in events:
        if e.break_idx is None:
            continue
        bi = e.break_idx
        if bi + horizon >= len(df):
            continue
        # original trend = always_in at second_conf; +1 up, -1 down, 0 none
        trend = e.context_always_in
        if trend == 0:
            continue
        # break direction of the DT/DB: DT breaks down, DB breaks up
        break_dir = -1 if e.kind == "double_top" else 1
        aligned = (trend == break_dir)  # break in the original trend direction
        ret = forward_return(df, bi, trend, horizon)
        if ret is None:
            continue
        rows.append({"aligned": bool(aligned), "ret_trend": ret,
                     "kind": e.kind, "context_ai": trend, "regime": e.context_regime})
    def stat(rs):
        if not rs:
            return {"n": 0}
        arr = np.array([r["ret_trend"] for r in rs])
        return {"n": len(rs), "mean": float(arr.mean()),
                "win": float((arr > 0).mean()),
                "se": float(arr.std(ddof=1) / np.sqrt(len(arr))) if len(arr) > 1 else None}
    return {"aligned_with_trend_break": stat([r for r in rows if r["aligned"]]),
            "counter_trend_break": stat([r for r in rows if not r["aligned"]])}


def breakout_test_claim(df, f, horizon=HORIZON):
    """C2: after a close breakout and return to the level, does it continue beyond?"""
    bt = detect_breakout_tests(df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy(),
                               atr=f.atr, lookback=20, tol_atr=0.15, max_bars=10)
    h = df["high"].to_numpy(float); l = df["low"].to_numpy(float); c = df["close"].to_numpy(float)
    n = len(c)
    rows = []
    for x in bt:
        if x.test_idx is None or x.test_idx + 2 >= n:
            continue
        # continuation: price closes beyond the level within the next horizon bars
        d = x.direction
        end = min(n - 1, x.test_idx + horizon)
        seg = c[x.test_idx + 1:end + 1]
        if len(seg) == 0:
            continue
        cont = bool((seg > x.level).any()) if d > 0 else bool((seg < x.level).any())
        # failed: closes back beyond the level in opposite direction (beyond the breakout bar's extreme)
        rows.append({"direction": d, "tested": True, "continue": cont})
    tested = rows
    all_bt = bt
    def rate(rs, key):
        return float(np.mean([r[key] for r in rs])) if rs else float("nan")
    return {"breakouts": len(all_bt), "tested": len(tested),
            "test_rate": len(tested) / len(all_bt) if all_bt else None,
            "continue_rate": rate(tested, "continue"),
            "up": rate([r for r in tested if r["direction"] > 0], "continue"),
            "down": rate([r for r in tested if r["direction"] < 0], "continue")}


def run(symbol):
    df = load(symbol, "M15")
    f = features(df)
    ev = detect_double_patterns(df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy(),
                                atr=f.atr, always_in=f.always_in, regime=f.regime, regime_names=REGIME_NAMES)
    c1 = context_claim(df, f, ev)
    c2 = breakout_test_claim(df, f)
    # null
    dfv = vol_surrogate(df, seed=4)
    fv = features(dfv)
    evv = detect_double_patterns(dfv["high"].to_numpy(), dfv["low"].to_numpy(), dfv["close"].to_numpy(),
                                 atr=fv.atr, always_in=fv.always_in, regime=fv.regime, regime_names=REGIME_NAMES)
    c1v = context_claim(dfv, fv, evv)
    c2v = breakout_test_claim(dfv, fv)
    return {"symbol": symbol, "C1": c1, "C1_null": c1v, "C2": c2, "C2_null": c2v}


def main():
    out = {}
    for sym in ("XAUUSD", "NAS100", "US500", "XAGUSD", "EURUSD"):
        try:
            out[sym] = run(sym)
        except Exception as e:
            out[sym] = {"error": str(e)[:200]}
    json.dump(out, open(os.path.join(ROOT, "_pattern_validation2.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=str)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str)[:4000])


if __name__ == "__main__":
    main()
