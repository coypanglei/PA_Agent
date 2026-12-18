# -*- coding: utf-8 -*-
"""Validate video-derived pattern rules on local data (XAUUSD M15 + robustness).

Rules from the video series (E32 double top/bottom, E13/E31 measured move, E16 triangle,
E19 flag/H2, E28/29 wedge):
  R1  loose double top/bottom (two swing extremes within tol ATR) + neckline close break
  R2  after neckline break, measured-move target hit within max_bars
  R3  context: DT/DB inside an always-in trend is a flag (continuation), not a reversal
  R4  breakout test: close breakout of prior N-bar extreme is retested
  R5  alignment with LLM labels in records/pending (double_top_bottom)

Causal: events only use data up to confirmation.
"""
from __future__ import annotations

import json
import sys
import glob
import os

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

HIST = os.path.join(AGENT, "data", "history")
REGIME_NAMES = ("transition", "trend_up", "trend_down", "range", "spike_up", "spike_down")


def load(symbol, tf="M15"):
    return pd.read_parquet(os.path.join(HIST, f"{symbol}_{tf}.parquet"))


def features(df):
    bf = BarFrame(
        ts=df["ts"].to_numpy(), open=df["open"].to_numpy(), high=df["high"].to_numpy(),
        low=df["low"].to_numpy(), close=df["close"].to_numpy(),
        volume=df["volume"].to_numpy(), spread=df["spread"].fillna(0).to_numpy(),
        tf_ms=15 * 60 * 1000, tick=0.01, ts_server=df["ts_server"].to_numpy(),
    )
    return compute_features(bf, FeatureParams(), RegimeParams())


def vol_surrogate(df, seed=4):
    rng = np.random.default_rng(seed)
    o = df["open"].to_numpy(float); h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float); c = df["close"].to_numpy(float)
    prev_c = np.r_[c[0], c[:-1]]
    lg = np.log(o / prev_c); lh = np.log(h / o); ll = np.log(l / o); lc = np.log(c / o)
    s = rng.choice([-1.0, 1.0], size=len(o))
    lg2 = s * lg
    lh2 = np.where(s > 0, lh, -ll); ll2 = np.where(s > 0, ll, -lh); lc2 = s * lc
    c2 = c[0] * np.exp(np.cumsum(lg2 + lc2))
    prev2 = np.r_[c2[0], c2[:-1]]
    o2 = prev2 * np.exp(lg2)
    out = df.copy()
    out["open"] = o2; out["high"] = o2 * np.exp(lh2); out["low"] = o2 * np.exp(ll2); out["close"] = c2
    return out


def evaluate_events(df, f, events, max_bars=40):
    h = df["high"].to_numpy(float); l = df["low"].to_numpy(float); c = df["close"].to_numpy(float)
    n = len(c)
    rows = []
    for e in events:
        if e.break_idx is None:
            continue
        bi = e.break_idx
        end = min(n - 1, bi + max_bars)
        seg_c = c[bi + 1:end + 1]; seg_h = h[bi + 1:end + 1]; seg_l = l[bi + 1:end + 1]
        if len(seg_c) == 0:
            continue
        if e.kind == "double_top":
            hit = bool((seg_l <= e.target).any())
            retest = bool((seg_h >= e.neckline - 0.1 * abs(e.neckline - e.target)).any())
            fail = bool((seg_c > e.second_price).any())
        else:
            hit = bool((seg_h >= e.target).any())
            retest = bool((seg_l <= e.neckline + 0.1 * abs(e.target - e.neckline)).any())
            fail = bool((seg_c < e.second_price).any())
        rows.append({
            "kind": e.kind, "break_idx": bi, "target_hit": hit, "retest": retest,
            "fail": fail, "context_ai": e.context_always_in, "context_regime": e.context_regime,
            "height_atr": float(e.height / f.atr[bi]) if f.atr[bi] > 0 else 0.0,
        })
    return rows


def run_series(symbol, tf="M15"):
    df = load(symbol, tf)
    f = features(df)
    ev = detect_double_patterns(df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy(),
                                atr=f.atr, always_in=f.always_in, regime=f.regime, regime_names=REGIME_NAMES)
    rows = evaluate_events(df, f, ev)
    bt = detect_breakout_tests(df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy(), atr=f.atr)
    bt_tested = [x for x in bt if x.test_idx is not None]
    dfv = vol_surrogate(df, seed=4)
    fv = features(dfv)
    evv = detect_double_patterns(dfv["high"].to_numpy(), dfv["low"].to_numpy(), dfv["close"].to_numpy(),
                                 atr=fv.atr, always_in=fv.always_in, regime=fv.regime, regime_names=REGIME_NAMES)
    rowsv = evaluate_events(dfv, fv, evv)
    def rate(rs, key):
        return float(np.mean([r[key] for r in rs])) if rs else float("nan")
    out = {
        "symbol": symbol, "tf": tf, "bars": len(df),
        "events": len(ev), "broken": len(rows),
        "target_hit_rate": rate(rows, "target_hit"),
        "target_hit_rate_null": rate(rowsv, "target_hit"),
        "retest_rate": rate(rows, "retest"),
        "fail_rate": rate(rows, "fail"),
        "fail_rate_null": rate(rowsv, "fail"),
        "events_null": len(evv), "broken_null": len(rowsv),
        "by_context": {},
        "breakout_tests": len(bt), "breakout_tested_rate": len(bt_tested) / len(bt) if bt else None,
    }
    for ctx in ("trend_up", "trend_down", "range", "transition"):
        rs = [r for r in rows if r["context_regime"] == ctx]
        if rs:
            out["by_context"][ctx] = {
                "n": len(rs), "target_hit": rate(rs, "target_hit"), "fail": rate(rs, "fail"),
            }
    return out


def is_oos(symbol, tf="M15"):
    df = load(symbol, tf)
    f = features(df)
    ev = detect_double_patterns(df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy(),
                                atr=f.atr, always_in=f.always_in, regime=f.regime, regime_names=REGIME_NAMES)
    rows = evaluate_events(df, f, ev)
    mid = len(df) // 2
    res = {}
    for name, seg in (("IS", [r for r in rows if r["break_idx"] < mid]),
                      ("OOS", [r for r in rows if r["break_idx"] >= mid])):
        res[name] = {
            "n": len(seg),
            "target_hit": float(np.mean([r["target_hit"] for r in seg])) if seg else None,
            "fail": float(np.mean([r["fail"] for r in seg])) if seg else None,
        }
    return res


def align_with_records():
    df = load("XAUUSD", "M15")
    ts = df["ts"].to_numpy()
    recs = sorted(glob.glob(os.path.join(AGENT, "records", "pending", "*XAUUSD_15m.json")))
    results = []
    for fn in recs:
        try:
            d = json.load(open(fn, encoding="utf-8"))
        except Exception:
            continue
        pats = (d.get("stage1_diagnosis") or {}).get("detected_patterns") or []
        llm_dtb = "double_top_bottom" in pats
        k = d.get("kline_data") or []
        if not k:
            continue
        k1_ts = int(k[0]["ts_open"]) - 3 * 3600 * 1000
        idx = int(np.searchsorted(ts, k1_ts))
        if idx >= len(ts) or ts[idx] != k1_ts:
            idx = int(np.searchsorted(ts, k1_ts)) - 1
        if idx < 120:
            continue
        lo = max(0, idx - 120)
        seg = df.iloc[lo:idx + 1]
        fseg = features(seg)
        ev = detect_double_patterns(seg["high"].to_numpy(), seg["low"].to_numpy(), seg["close"].to_numpy(),
                                    atr=fseg.atr, swing_n=3, tol_atr=0.5, max_wait=40)
        recent = [e for e in ev if e.second_conf_idx >= len(seg) - 40 or
                  (e.break_idx is not None and e.break_idx >= len(seg) - 40)]
        results.append({
            "file": os.path.basename(fn), "llm_dtb": llm_dtb,
            "detector_dtb": bool(recent), "n_events_120": len(ev), "k1_ts": k1_ts,
        })
    n = len(results)
    tp = sum(1 for r in results if r["llm_dtb"] and r["detector_dtb"])
    llm_pos = sum(1 for r in results if r["llm_dtb"])
    det_pos = sum(1 for r in results if r["detector_dtb"])
    return {
        "records": n, "llm_dtb": llm_pos, "detector_dtb": det_pos,
        "agree_both": tp,
        "agree_rate_llm": tp / llm_pos if llm_pos else None,
        "agree_rate_det": tp / det_pos if det_pos else None,
        "samples": results[:5],
    }


def main():
    main_res = run_series("XAUUSD", "M15")
    iso = is_oos("XAUUSD", "M15")
    rob = {}
    for sym in ("NAS100", "US500", "XAGUSD", "EURUSD", "GBPUSD", "USDJPY"):
        try:
            rob[sym] = run_series(sym, "M15")
        except Exception as e:
            rob[sym] = {"error": str(e)[:200]}
    align = align_with_records()
    out = {"main": main_res, "is_oos": iso, "robustness": rob, "alignment": align}
    json.dump(out, open(os.path.join(ROOT, "_pattern_validation.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=str)
    print(json.dumps({k: out[k] for k in ("main", "is_oos")}, ensure_ascii=False, indent=2, default=str))
    print("ROBUSTNESS")
    for k, v in rob.items():
        if "error" in v:
            print(k, "ERROR", v["error"])
        else:
            print(k, "events", v["events"], "target_hit", round(v["target_hit_rate"], 3) if v["target_hit_rate"] == v["target_hit_rate"] else None,
                  "null", round(v["target_hit_rate_null"], 3) if v["target_hit_rate_null"] == v["target_hit_rate_null"] else None,
                  "fail", round(v["fail_rate"], 3) if v["fail_rate"] == v["fail_rate"] else None)
    print("ALIGN", json.dumps(align, ensure_ascii=False, default=str)[:800])


if __name__ == "__main__":
    main()
