"""Fetch 1-minute klines from data.binance.vision monthly archives.

api.binance.com returns HTTP 451 from this region, but the public archive host
data.binance.vision works. Monthly zips are ~10 MB and contain raw 1m klines:
  open_time, open, high, low, close, volume, close_time, quote_volume, ...

Usage:
    python tools/eng_fetch_binance_m1.py --symbol BTCUSD --market BTCUSDT --start 2021-01 --end 2026-11
    python tools/eng_fetch_binance_m1.py --symbol BTCUSD --start 2021-01 --merge
"""
from __future__ import annotations

import argparse
import csv
import io
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.data.store import COLUMNS, HISTORY_DIR, bars_path, load_df, save_bars  # noqa: E402

ARCHIVE = "https://data.binance.vision/data/spot/monthly/klines/{market}/1m/{market}-1m-{ym}.zip"


def month_list(start: str, end: str) -> list[str]:
    a = pd.Period(start, freq="M")
    b = pd.Period(end, freq="M")
    out = []
    while a <= b:
        out.append(f"{a.year:04d}-{a.month:02d}")
        a += 1
    return out


def fetch_month(market: str, ym: str) -> pd.DataFrame | None:
    url = ARCHIVE.format(market=market, ym=ym)
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            raw = urllib.request.urlopen(req, timeout=120).read()
            break
        except Exception as exc:  # noqa: BLE001
            if attempt == 3:
                print(f"  {ym}: skip ({type(exc).__name__} {str(exc)[:60]})")
                return None
            time.sleep(2 * (attempt + 1))
    z = zipfile.ZipFile(io.BytesIO(raw))
    name = z.namelist()[0]
    ts, o, h, lo, c, v = [], [], [], [], [], []
    with z.open(name) as fh:
        rd = csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))
        for row in rd:
            if not row or not row[0].isdigit():
                continue
            ts.append(int(row[0]))
            o.append(float(row[1]))
            h.append(float(row[2]))
            lo.append(float(row[3]))
            c.append(float(row[4]))
            v.append(float(row[5]))
    if not ts:
        return None
    ts_a = np.array(ts, dtype=np.int64)
    # Some archive months store microseconds instead of milliseconds.
    if ts_a.size and int(np.median(ts_a)) > 10**13:
        ts_a = ts_a // 1000
    return pd.DataFrame({
        "ts": ts_a,
        "ts_server": ts_a,
        "open": np.array(o),
        "high": np.array(h),
        "low": np.array(lo),
        "close": np.array(c),
        "volume": np.array(v),
        "spread": 0.0,
    })


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--market", default="BTCUSDT")
    ap.add_argument("--start", default="2021-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--merge", action="store_true")
    args = ap.parse_args()
    symbol = args.symbol.upper()
    end = args.end or pd.Timestamp.utcnow().strftime("%Y-%m")
    months = month_list(args.start, end)
    print(f"{args.market} 1m monthly archives: {months[0]} .. {months[-1]} ({len(months)} months)")
    parts = []
    for ym in months:
        df = fetch_month(args.market, ym)
        if df is None:
            continue
        print(f"  {ym}: {len(df):,} bars", flush=True)
        parts.append(df)
    if not parts:
        print("no data fetched")
        return 1
    new = pd.concat(parts, ignore_index=True)
    path = bars_path(symbol, "M1")
    if args.merge and path.exists():
        old = load_df(symbol, "M1")
        new = pd.concat([old, new], ignore_index=True)
        print(f"merging with existing {len(old):,}")
    new = new[COLUMNS].sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    if path.exists():
        bak = HISTORY_DIR / f"{symbol}_M1.parquet.bak_before_binance"
        if not bak.exists():
            shutil.copy2(path, bak)
            print("backup:", bak.name)
    save_bars(new, symbol, "M1")
    print(f"saved {symbol} M1: {len(new):,} bars  {pd.to_datetime(new.ts.min(), unit='ms', utc=True)} -> {pd.to_datetime(new.ts.max(), unit='ms', utc=True)}")
    print(f"next: python tools/eng_rebuild_m15_from_m1.py --symbol {symbol} --apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
