"""Import yearly M1 CSVs into data/history/<SYMBOL>_M1.parquet.

CSV format (same as the XAUUSD year files):
    datetime_utc, open, high, low, close, volume
    datetime_utc is UTC, e.g. 2021-01-04 00:00:00

Usage:
    python tools/eng_import_m1_csv.py --symbol BTCUSD --files D:\\data\\BTCUSD_2021年_1min.csv D:\\data\\BTCUSD_2022年_1min.csv
    python tools/eng_import_m1_csv.py --symbol BTCUSD --files <...> --replace
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.data.store import COLUMNS, HISTORY_DIR, bars_path, load_df, save_bars  # noqa: E402


def load_one(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    cols = {c.lower().strip(): c for c in raw.columns}
    tcol = cols.get("datetime_utc") or cols.get("datetime") or cols.get("time") or raw.columns[0]
    utc = pd.to_datetime(raw[tcol], utc=True)
    ts = (utc.astype("int64") // 1_000_000).astype(np.int64)
    return pd.DataFrame({
        "ts": ts,
        "ts_server": ts,
        "open": raw[cols.get("open", "open")].astype(float),
        "high": raw[cols.get("high", "high")].astype(float),
        "low": raw[cols.get("low", "low")].astype(float),
        "close": raw[cols.get("close", "close")].astype(float),
        "volume": raw[cols["volume"]].astype(float) if "volume" in cols else 0.0,
        "spread": 0.0,
    })


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--files", nargs="+", required=True)
    ap.add_argument("--replace", action="store_true", help="replace existing M1 instead of merging")
    args = ap.parse_args()
    symbol = args.symbol.upper()
    parts = []
    for f in args.files:
        p = Path(f)
        if not p.exists():
            raise FileNotFoundError(p)
        df = load_one(p)
        print(f"  {p.name}: {len(df):,}  {pd.to_datetime(df.ts.min(), unit='ms', utc=True)} -> {pd.to_datetime(df.ts.max(), unit='ms', utc=True)}")
        parts.append(df)
    new = pd.concat(parts, ignore_index=True)
    path = bars_path(symbol, "M1")
    if path.exists() and not args.replace:
        old = load_df(symbol, "M1")
        new = pd.concat([old, new], ignore_index=True)
        print(f"merging with existing {len(old):,} bars")
    new = new[COLUMNS].sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    if path.exists():
        bak = HISTORY_DIR / f"{symbol}_M1.parquet.bak_before_csv_import"
        if not bak.exists():
            shutil.copy2(path, bak)
            print("backup:", bak.name)
    save_bars(new, symbol, "M1")
    print(f"saved {symbol} M1: {len(new):,} bars  {pd.to_datetime(new.ts.min(), unit='ms', utc=True)} -> {pd.to_datetime(new.ts.max(), unit='ms', utc=True)}")
    print("next: python tools/eng_rebuild_m15_from_m1.py --symbol " + symbol + " --apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
