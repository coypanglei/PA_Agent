# -*- coding: utf-8 -*-
"""Screen rule-status filters on baseline trades: delta R, IS/OOS, by setup."""
from __future__ import annotations
import json, os
import pandas as pd

ROOT = r"D:\project\2026\PA_Agent"
df = pd.read_json(os.path.join(ROOT, "_pattern_rule_experiment.json"), orient=None) if False else None
# rebuild from the experiment json: it stored only summary. Recompute rows from saved? Instead re-run lightweight:
import sys
sys.path.insert(0, os.path.join(ROOT, "PA_Agent")); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

def load_rows():
    # rows were not saved; re-run the experiment part with caching
    import numpy as np, types
    if "PyQt6" not in sys.modules:
        qt = types.ModuleType("PyQt6"); core = types.ModuleType("PyQt6.QtCore")
        class QObject: pass
        class _Sig:
            def connect(self, *a, **k): pass
            def emit(self, *a, **k): pass
        def pyqtSignal(*a, **k): return _Sig()
        core.QObject = QObject; core.pyqtSignal = pyqtSignal
        sys.modules["PyQt6"] = qt; sys.modules["PyQt6.QtCore"] = core
    from pa_engine.config import load_params
    from pa_engine.features.compute import compute_features
    from pa_engine.features.pattern_rules import evaluate_pattern_rules
    from pa_engine.core.types import BarFrame
    from pa_agent.ai.feature_rules import evaluate_feature_rules
    from pa_agent.ai.market_features import compute_simple_market_features
    from pa_agent.data.base import KlineBar, KlineFrame, IndicatorBundle
    AGENT = os.path.join(ROOT, "PA_Agent")
    p = load_params("v064")
    bars = pd.read_parquet(os.path.join(AGENT, "data", "history", "XAUUSD_M15.parquet"))
    bf = BarFrame(ts=bars["ts"].to_numpy(), open=bars["open"].to_numpy(), high=bars["high"].to_numpy(),
                  low=bars["low"].to_numpy(), close=bars["close"].to_numpy(), volume=bars["volume"].to_numpy(),
                  spread=bars["spread"].fillna(0).to_numpy(), tf_ms=900000, tick=0.01, ts_server=bars["ts_server"].to_numpy())
    f = compute_features(bf, p.features, p.regime)
    ts = bars["ts"].to_numpy()
    tr = pd.read_parquet(os.path.join(AGENT, "reports", "backtest", "20261218-081022_v064_2009-01-01_2026-12-10", "trades.parquet"))
    rows = []
    for _, row in tr.iterrows():
        sig_ts = int(row["signal_ts"]) - 900000
        i = int(np.searchsorted(ts, sig_ts))
        if i >= len(ts) or ts[i] != sig_ts or i < 120:
            continue
        lo = max(0, i - 300)
        pr = evaluate_pattern_rules(bars["high"].to_numpy()[lo:i+1], bars["low"].to_numpy()[lo:i+1],
                                    bars["close"].to_numpy()[lo:i+1], atr=f.atr[lo:i+1], always_in=f.always_in[lo:i+1], lookback=60)
        flo = max(0, i - 119)
        seg = bars.iloc[flo:i+1]; chrono = list(seg.itertuples(index=False)); nb = len(chrono)
        kbars = [KlineBar(seq=j+1, ts_open=float(chrono[nb-1-j].ts), open=float(chrono[nb-1-j].open),
                          high=float(chrono[nb-1-j].high), low=float(chrono[nb-1-j].low),
                          close=float(chrono[nb-1-j].close), volume=float(chrono[nb-1-j].volume)) for j in range(nb)]
        frame = KlineFrame(symbol="XAUUSD", timeframe="15m", bars=tuple(kbars),
                           indicators=IndicatorBundle(ema20=tuple(reversed(f.ema[flo:i+1])), atr14=tuple(reversed(f.atr[flo:i+1]))),
                           snapshot_ts_local_ms=1)
        mf = compute_simple_market_features(frame, lookback=40)
        fr = evaluate_feature_rules(mf)
        rec = {"trade_id": row["trade_id"], "setup": row["setup"], "side": int(row["side"]), "r": float(row["r"]),
               "regime": row["regime"], "signal_ts": int(row["signal_ts"])}
        for rr in pr: rec["P:"+rr.id] = rr.status
        for rr in fr: rec["F:"+rr.id] = rr.status
        rows.append(rec)
    return pd.DataFrame(rows)

df = load_rows()
df.to_json(os.path.join(ROOT, "_rule_rows.json"), orient="records", force_ascii=False)
print("rows", len(df))
base_r = df["r"].sum()
mid = int(df["signal_ts"].median())
out = []
for col in [c for c in df.columns if c.startswith("P:") or c.startswith("F:")]:
    for st, g in df.groupby(col):
        drop = df[df[col] != st]
        keep = df[df[col] == st]
        is_ = keep[keep["signal_ts"] < mid]["r"]; oos = keep[keep["signal_ts"] >= mid]["r"]
        out.append({"rule": col, "status": st, "n": len(keep), "total_r": round(float(keep["r"].sum()),2),
                    "exp": round(float(keep["r"].mean()),3) if len(keep) else None,
                    "drop_total_r": round(float(drop["r"].sum()),2),
                    "delta_if_drop": round(float(drop["r"].sum()-base_r),2),
                    "keep_is_n": len(is_), "keep_is_exp": round(float(is_.mean()),3) if len(is_) else None,
                    "keep_oos_n": len(oos), "keep_oos_exp": round(float(oos.mean()),3) if len(oos) else None})
out.sort(key=lambda x: x["delta_if_drop"], reverse=True)
json.dump(out, open(os.path.join(ROOT, "_rule_screen.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("baseline total", round(base_r,2))
for o in out[:15]:
    print(o["rule"], o["status"], "n", o["n"], "exp", o["exp"], "delta_drop", o["delta_if_drop"], "IS", o["keep_is_exp"], "OOS", o["keep_oos_exp"])
