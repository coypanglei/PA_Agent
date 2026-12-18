# -*- coding: utf-8 -*-
"""Experiment: do the new pattern/feature rules add value on v064 baseline trades?

For each baseline trade (signal bar i) we evaluate the rule ledger causally on a
prefix ending at i, then group trades by rule status and compare expectancy.
No live/LLM involved. Output: _pattern_rule_experiment.json + printed tables.
"""
from __future__ import annotations
import json, os, sys, types

ROOT = r"D:\project\2026\PA_Agent"
AGENT = os.path.join(ROOT, "PA_Agent")
sys.path.insert(0, AGENT); sys.path.insert(0, os.path.join(ROOT, "_pydeps"))

# stub PyQt6 so pa_agent.util import chain works headless
if "PyQt6" not in sys.modules:
    qt = types.ModuleType("PyQt6"); core = types.ModuleType("PyQt6.QtCore")
    class QObject: pass
    class _Sig:
        def connect(self, *a, **k): pass
        def emit(self, *a, **k): pass
    def pyqtSignal(*a, **k): return _Sig()
    core.QObject = QObject; core.pyqtSignal = pyqtSignal
    sys.modules["PyQt6"] = qt; sys.modules["PyQt6.QtCore"] = core

import numpy as np
import pandas as pd

from pa_engine.config import load_params, FeatureParams, RegimeParams
from pa_engine.features.compute import compute_features, REGIMES
from pa_engine.features.pattern_rules import evaluate_pattern_rules
from pa_engine.core.types import BarFrame
from pa_agent.ai.feature_rules import evaluate_feature_rules
from pa_agent.ai.market_features import compute_simple_market_features
from pa_agent.data.base import KlineBar, KlineFrame, IndicatorBundle

HIST = os.path.join(AGENT, "data", "history")
RUN = os.path.join(AGENT, "reports", "backtest", "20261218-081022_v064_2009-01-01_2026-12-10")

def main():
    p = load_params("v064")
    bars_df = pd.read_parquet(os.path.join(HIST, "XAUUSD_M15.parquet"))
    bf = BarFrame(ts=bars_df["ts"].to_numpy(), open=bars_df["open"].to_numpy(),
                  high=bars_df["high"].to_numpy(), low=bars_df["low"].to_numpy(),
                  close=bars_df["close"].to_numpy(), volume=bars_df["volume"].to_numpy(),
                  spread=bars_df["spread"].fillna(0).to_numpy(), tf_ms=900000, tick=0.01,
                  ts_server=bars_df["ts_server"].to_numpy())
    f = compute_features(bf, p.features, p.regime)
    ts = bars_df["ts"].to_numpy()
    trades = pd.read_parquet(os.path.join(RUN, "trades.parquet"))
    print("trades", len(trades))

    rows = []
    for k, row in trades.iterrows():
        sig_ts = int(row["signal_ts"]) - 900000
        i = int(np.searchsorted(ts, sig_ts))
        if i >= len(ts) or ts[i] != sig_ts or i < 120:
            continue
        lo = max(0, i - 300)
        hi = i + 1
        h = bars_df["high"].to_numpy()[lo:hi]
        l = bars_df["low"].to_numpy()[lo:hi]
        c = bars_df["close"].to_numpy()[lo:hi]
        atr = f.atr[lo:hi]
        ai = f.always_in[lo:hi]
        prules = evaluate_pattern_rules(h, l, c, atr=atr, always_in=ai, lookback=60)
        # feature rules on newest-first frame of last 120 bars
        flo = max(0, i - 119)
        seg = bars_df.iloc[flo:i + 1]
        chrono = list(seg.itertuples(index=False))
        nb = len(chrono)
        kbars = []
        for j in range(nb):
            r = chrono[nb - 1 - j]
            kbars.append(KlineBar(seq=j + 1, ts_open=float(r.ts), open=float(r.open),
                                  high=float(r.high), low=float(r.low), close=float(r.close),
                                  volume=float(r.volume)))
        ema = list(reversed(f.ema[flo:i + 1]))
        atr_l = list(reversed(f.atr[flo:i + 1]))
        frame = KlineFrame(symbol="XAUUSD", timeframe="15m", bars=tuple(kbars),
                           indicators=IndicatorBundle(ema20=tuple(ema), atr14=tuple(atr_l)),
                           snapshot_ts_local_ms=1)
        mf = compute_simple_market_features(frame, lookback=40)
        frules = evaluate_feature_rules(mf)
        rec = {"trade_id": row["trade_id"], "setup": row["setup"], "side": int(row["side"]),
               "r": float(row["r"]), "regime": row["regime"], "signal_ts": int(row["signal_ts"])}
        for rr in prules:
            rec["P:" + rr.id] = rr.status
        for rr in frules:
            rec["F:" + rr.id] = rr.status
        rows.append(rec)
        if (k + 1) % 200 == 0:
            print("processed", k + 1, flush=True)
    out = pd.DataFrame(rows)
    print("evaluated", len(out))
    # group stats per rule
    summary = {}
    for col in [c for c in out.columns if c.startswith("P:") or c.startswith("F:")]:
        g = out.groupby(col)["r"].agg(["count", "sum", "mean"])
        summary[col] = {idx: {"n": int(v["count"]), "total_r": round(float(v["sum"]), 2),
                              "exp": round(float(v["mean"]), 3)} for idx, v in g.iterrows()}
    base = {"n": int(len(out)), "total_r": round(float(out["r"].sum()), 2),
            "exp": round(float(out["r"].mean()), 3)}
    res = {"baseline": base, "rules": summary}
    json.dump(res, open(os.path.join(ROOT, "_pattern_rule_experiment.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2, default=str)
    print("BASELINE", base)
    for col, st in summary.items():
        if len(st) > 1:
            print(col, {k: (v["n"], v["exp"]) for k, v in st.items()})

if __name__ == "__main__":
    main()
