"""Rebuild dense <SYMBOL>_<TF> history from dense M1 and optionally recompute splits.

Usage:
    python tools/eng_rebuild_m15_from_m1.py --symbol BTCUSD
    python tools/eng_rebuild_m15_from_m1.py --symbol XAUUSD --tf M5 --apply
    python tools/eng_rebuild_m15_from_m1.py --symbol XAUUSD --tf M15 --apply --resplit
Without --apply it only prints what would change.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.registry import make_splits, save_splits  # noqa: E402
from pa_engine.data.quality import check_bars, dense_start_ms  # noqa: E402
from pa_engine.data.store import COLUMNS, HISTORY_DIR, TF_MS, bars_path, load_df, save_bars  # noqa: E402


def build_tf_from_m1(symbol: str, tf: str = "M15") -> pd.DataFrame:
    rule = {"M5": "5min", "M15": "15min", "M30": "30min", "H1": "1h"}[tf]
    m1 = load_df(symbol, "M1")
    idx = pd.to_datetime(m1["ts"], unit="ms", utc=True)
    x = m1.set_index(idx)
    agg = x.resample(rule).agg(
        ts_server=("ts_server", "first"),
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        spread=("spread", "last"),
    ).dropna(subset=["open"])
    # pandas >= 3 keeps datetime64[ms] (not ns), so view("int64") is already ms.
    # Drop the zone first, then cast to ns, so the unit is explicit.
    _naive = agg.index.tz_convert("UTC").tz_localize(None) if agg.index.tz is not None else agg.index
    agg["ts"] = (_naive.astype("datetime64[ns]").astype("int64") // 10**6).astype("int64")
    agg = agg.reset_index(drop=True)[COLUMNS].sort_values("ts")
    old = load_df(symbol, tf) if bars_path(symbol, tf).exists() else m1.iloc[0:0]
    # Keep every old bar not covered by the M1 reconstruction.  Bars inside
    # the reconstructed range are authoritative; gaps between reconstructed
    # segments must not delete existing higher-timeframe history.
    merged = pd.concat([old, agg], ignore_index=True).sort_values("ts")
    return merged.drop_duplicates("ts", keep="last").reset_index(drop=True)[COLUMNS]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--tf", default="M15", choices=["M5", "M15", "M30", "H1"])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--resplit", action="store_true", help="also rewrite config/engine/splits.json")
    args = ap.parse_args()
    symbol = args.symbol.upper()
    tf = args.tf
    merged = build_tf_from_m1(symbol, tf)
    tf_ms = TF_MS[tf]
    new_dense = int(dense_start_ms(merged, tf_ms))
    qpath = HISTORY_DIR / "data_quality.json"
    quality = json.loads(qpath.read_text(encoding="utf-8")) if qpath.exists() else {}
    before = quality.get(tf, {}).get("dense_start")
    path = bars_path(symbol, tf)
    existed = path.exists()
    old_bars = len(load_df(symbol, tf)) if existed else 0
    print(f"{symbol} {tf} bars: {old_bars} -> {len(merged)}")
    print(f"dense_start: {before} -> {new_dense} ({pd.to_datetime(new_dense, unit='ms')})")
    print(f"first ts: {pd.to_datetime(int(merged['ts'].iloc[0]), unit='ms')}")
    q = check_bars(merged, tf_ms)
    q["dense_start"] = new_dense
    quality[tf] = q
    if not args.apply:
        print("(dry run; pass --apply to write)")
        return 0
    bak = path.with_suffix(".parquet.bak_before_m1_resample")
    if existed and not bak.exists():
        shutil.copy(path, bak)
        print("backup:", bak.name)
    save_bars(merged, symbol, tf)
    qpath.write_text(json.dumps(quality, indent=2), encoding="utf-8")
    print("written:", symbol, tf, "parquet, data_quality.json")
    if args.resplit:
        splits = make_splits(new_dense, int(merged["ts"].iloc[-1]))
        save_splits(splits)
        print("splits rewritten:", {k: [pd.to_datetime(v, unit="ms").strftime("%Y-%m-%d") for v in splits[k]] for k in ("train", "validate", "holdout")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
