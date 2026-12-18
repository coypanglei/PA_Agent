# -*- coding: utf-8 -*-
"""Alignment sweep: which detector variant best matches the LLM's double_top_bottom labels?

LLM labels in records/pending come from a prompt whose 文件28 definition includes both
swing DT/DB and *micro* double tops/bottoms (adjacent bars within 0.02 ATR).
Sweep swing_n, tol_atr, recency window, and add a micro-double detector.
"""
from __future__ import annotations
import json, os, sys, glob
import numpy as np
import pandas as pd

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))
from pa_engine.features.patterns import detect_double_patterns
from validate_patterns import load, features

HIST = os.path.join(AGENT, "data", "history")


def micro_double_flags(h, l, atr, tol=0.02):
    n = len(h)
    out = np.zeros(n, bool)
    for i in range(1, n):
        t = tol * atr[i] if atr[i] > 0 else 0.0
        if abs(h[i] - h[i - 1]) <= t or abs(l[i] - l[i - 1]) <= t:
            out[i] = True
    return out


def align_variant(records, df, ts, swing_n, tol_atr, window, use_micro):
    h = df["high"].to_numpy(); l = df["low"].to_numpy(); c = df["close"].to_numpy()
    f = features(df)
    md = micro_double_flags(h, l, f.atr) if use_micro else None
    llm_pos = det_pos = tp = 0
    for rec in records:
        k1_ts = rec["k1_ts"]
        idx = int(np.searchsorted(ts, k1_ts))
        if idx >= len(ts) or ts[idx] != k1_ts:
            idx -= 1
        if idx < 120:
            continue
        lo = max(0, idx - 120)
        seg = df.iloc[lo:idx + 1]
        fseg = features(seg)
        ev = detect_double_patterns(seg["high"].to_numpy(), seg["low"].to_numpy(), seg["close"].to_numpy(),
                                    atr=fseg.atr, swing_n=swing_n, tol_atr=tol_atr, max_wait=window)
        recent = [e for e in ev if e.second_conf_idx >= len(seg) - window or
                  (e.break_idx is not None and e.break_idx >= len(seg) - window)]
        d = bool(recent)
        if use_micro and md is not None:
            d = d or bool(md[idx - window + 1:idx + 1].any())
        llm_pos += rec["llm_dtb"]; det_pos += d
        tp += rec["llm_dtb"] and d
    return {"records": len(records), "llm_dtb": llm_pos, "detector_dtb": det_pos,
            "both": tp, "recall_llm": tp / llm_pos if llm_pos else None,
            "precision_det": tp / det_pos if det_pos else None,
            "f1": (2 * tp / (llm_pos + det_pos)) if (llm_pos + det_pos) else None}


def main():
    df = load("XAUUSD", "M15")
    ts = df["ts"].to_numpy()
    recs = []
    for fn in sorted(glob.glob(os.path.join(AGENT, "records", "pending", "*XAUUSD_15m.json"))):
        try:
            d = json.load(open(fn, encoding="utf-8"))
        except Exception:
            continue
        pats = (d.get("stage1_diagnosis") or {}).get("detected_patterns") or []
        k = d.get("kline_data") or []
        if not k:
            continue
        k1_ts = int(k[0]["ts_open"]) - 3 * 3600 * 1000
        recs.append({"file": os.path.basename(fn), "llm_dtb": "double_top_bottom" in pats, "k1_ts": k1_ts})
    out = []
    for swing_n in (2, 3):
        for tol_atr in (0.3, 0.5, 0.8):
            for window in (10, 20, 40):
                for use_micro in (False, True):
                    r = align_variant(recs, df, ts, swing_n, tol_atr, window, use_micro)
                    r.update({"swing_n": swing_n, "tol_atr": tol_atr, "window": window, "micro": use_micro})
                    out.append(r)
    out.sort(key=lambda x: (x["f1"] or 0), reverse=True)
    json.dump(out, open(os.path.join(ROOT, "_pattern_alignment_sweep.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    for r in out[:12]:
        print(r["swing_n"], r["tol_atr"], r["window"], "micro", r["micro"],
              "llm", r["llm_dtb"], "det", r["detector_dtb"], "both", r["both"],
              "recall", round(r["recall_llm"] or 0, 3), "prec", round(r["precision_det"] or 0, 3),
              "f1", round(r["f1"] or 0, 3))


if __name__ == "__main__":
    main()
