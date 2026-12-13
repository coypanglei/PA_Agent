"""Import externally sourced XAUUSD M1 history (HistData.com / Dukascopy) into the store.

Why: the MT5 export only reaches 2021, so the strategy has at most 5.9 years. Free
sources go back much further -- HistData from 2009 on M1, Dukascopy from 2003 on ticks.

Supported input layouts (auto-detected, case-insensitive):

  HistData M1 (semicolon, DD.MM.YYYY HH:MM, **no timezone suffix, values are EST/EDT**)
      01.02.2009 00:00;0929.90;0931.90;0927.90;0928.60;0

  HistData M1 with GMT suffix
      2009.02.01,00:00,0929.90,0931.90,0927.90,0928.60,0

  Dukascopy / generic ISO (comma)
      2009-02-01T00:00:00Z,929.90,931.90,927.90,928.60,0

  Already-normalised (comma, datetime_utc)
      datetime_utc,open,high,low,close,volume

HistData quotes in New York time (EST/EDT, DST-aware). The importer converts those to
UTC; pass --histdata-local=UTC to skip the conversion when the file is already UTC.

Usage:
    python tools/eng_import_external_m1.py --files XAUUSD_2009.csv XAUUSD_2010.csv
    python tools/eng_import_external_m1.py --files ... --histdata-local=UTC --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.data.store import bars_path, load_df, save_bars  # noqa: E402


def _detect_sep(line: str) -> str:
    for sep in (";", ",", "\t", "|"):
        if sep in line:
            return sep
    return ","


def _read_any(path: Path) -> pd.DataFrame:
    """Read one CSV of any supported layout into a normalised OHLC frame."""
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        first = fh.readline()
    sep = _detect_sep(first)
    raw = pd.read_csv(path, sep=sep, header=None, engine="python")
    # drop a header row if the first cell is not a date
    if len(raw) and not str(raw.iloc[0, 0])[:4].isdigit():
        raw = raw.iloc[1:].reset_index(drop=True)
    if raw.shape[1] < 5:
        raise ValueError(f"{path.name}: expected at least 5 columns, got {raw.shape[1]}")

    c0 = raw[0].astype(str).str.strip()
    first = c0.iloc[0]
    _y_first = r"^\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}"
    _d_first = r"^\d{1,2}[.\-/]\d{1,2}[.\-/]\d{4}"
    has_date = bool(pd.Series([first]).str.match(_y_first).iloc[0] or pd.Series([first]).str.match(_d_first).iloc[0])
    col0_has_time = bool(pd.Series([first]).str.contains(r"\s\d{1,2}:\d{2}").iloc[0]) or ("T" in first)
    col1_is_time = bool(pd.Series([str(raw.iloc[0, 1]).strip()]).str.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?").iloc[0])
    _compact = bool(pd.Series([first]).str.match(r"^\d{8}\s+\d{4,6}$").iloc[0])
    if _compact:
        # HistData Generic ASCII: "20100103 180000;o;h;l;c;v"
        stamp = pd.to_datetime(c0, format="%Y%m%d %H%M%S", errors="coerce")
        px = raw[[1, 2, 3, 4]]
        px.columns = ["open", "high", "low", "close"]
        t = stamp.dt.tz_localize(NY_TZ, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
        keep = t.notna()
        epoch_ms = (t[keep].astype("datetime64[ns, UTC]").astype("int64") // 1_000_000).astype(np.int64)
        return pd.DataFrame({
            "ts": epoch_ms,
            "open": px["open"][keep].astype(float),
            "high": px["high"][keep].astype(float),
            "low": px["low"][keep].astype(float),
            "close": px["close"][keep].astype(float),
        })
    if has_date and col0_has_time:
        # "2009.02.01 00:00" or ISO: whole stamp in col0, OHLC from col1
        stamp = c0.str.replace(".", "-", regex=False)
        px = raw[[1, 2, 3, 4]]
    elif has_date and col1_is_time:
        # date in col0, time in col1, OHLC from col2
        stamp = c0.str.replace(".", "-", regex=False) + " " + raw[1].astype(str).str.strip()
        px = raw[[2, 3, 4, 5]]
    else:
        raise ValueError(f"{path.name}: cannot locate the timestamp column (first cell {first!r})")
    px.columns = ["open", "high", "low", "close"]

    # DD.MM.YYYY needs dayfirst; YYYY.MM.DD and ISO must not use it
    _dayfirst = bool(pd.Series([first]).str.match(_d_first).iloc[0])
    t = pd.to_datetime(stamp, errors="coerce", format="mixed", dayfirst=_dayfirst)
    bad = t.isna()
    if bad.any():
        raise ValueError(f"{path.name}: {int(bad.sum())} unparsable timestamps, e.g. {stamp[bad].iloc[0]!r}")
    # HistData uses a bare NY local clock; everything else carries a zone or is treated as UTC
    if t.dt.tz is None:
        t = t.dt.tz_localize(NY_TZ, ambiguous="NaT", nonexistent="NaT")
    t = t.dt.tz_convert("UTC")
    keep = t.notna()
    # pandas >= 2 stores tz-aware datetimes as ns; convert through epoch seconds explicitly
    epoch_ms = (t[keep].view("int64") // 1_000_000).astype(np.int64) if hasattr(t, "view") else None
    if epoch_ms is None or len(epoch_ms) == 0 or int(epoch_ms.iloc[0]) < 0:
        epoch_ms = (t[keep].astype("datetime64[ns, UTC]").astype("int64") // 1_000_000).astype(np.int64)
    return pd.DataFrame({
        "ts": epoch_ms,
        "open": px["open"][keep].astype(float),
        "high": px["high"][keep].astype(float),
        "low": px["low"][keep].astype(float),
        "close": px["close"][keep].astype(float),
    })
try:
    from zoneinfo import ZoneInfo
    NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    NY_TZ = None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--files", nargs="+", required=True)
    ap.add_argument("--histdata-local", choices=["NY", "UTC"], default="NY",
                    help="how to read a bare (zone-less) timestamp: NY wall clock or UTC")
    ap.add_argument("--replace", action="store_true", help="replace M1 instead of merging")
    ap.add_argument("--dry-run", action="store_true", help="report only, do not write")
    args = ap.parse_args()

    global NY_TZ
    if args.histdata_local == "UTC":
        NY_TZ = None  # bare stamps are then treated as UTC below

    parts = []
    for f in args.files:
        p = Path(f)
        if not p.exists():
            raise FileNotFoundError(p)
        df = _read_any(p)
        lo = pd.to_datetime(int(df.ts.min()), unit="ms", utc=True)
        hi = pd.to_datetime(int(df.ts.max()), unit="ms", utc=True)
        print(f"  {p.name}: {len(df):,} rows  {lo} -> {hi}")
        parts.append(df)

    new = pd.concat(parts, ignore_index=True).sort_values("ts").drop_duplicates("ts")
    print(f"  merged: {len(new):,} rows after dedupe")

    path = bars_path(args.symbol, "M1")
    if path.exists() and not args.replace:
        old = load_df(args.symbol, "M1")
        before = len(old)
        dup = int(old["ts"].isin(set(new["ts"])).sum())
        merged = pd.concat([old, new], ignore_index=True).sort_values("ts").drop_duplicates("ts")
        print(f"  existing: {before:,} rows; overlap {dup:,}; merged -> {len(merged):,}")
        out = merged
    else:
        out = new

    # sanity: overlapping region must agree, otherwise a source offset is wrong
    if path.exists() and not args.replace:
        chk = old.merge(new, on="ts", suffixes=("_o", "_n"))
        if len(chk) > 100:
            for c in ("open", "high", "low", "close"):
                d = (chk[f"{c}_n"] - chk[f"{c}_o"]).abs()
                med = float(d.median())
                print(f"  overlap {c}: median diff {med:.4f}, p99 {float(d.quantile(0.99)):.4f}")
            if float((chk["close_n"] - chk["close_o"]).abs().median()) > 1.0:
                print("  WARNING: overlap differs by more than 1.00 -- check the timezone flag")

    if args.dry_run:
        print("  dry run: nothing written")
        return 0

    full = pd.DataFrame({
        "ts": out["ts"].astype(np.int64),
        "ts_server": out["ts"].astype(np.int64),
        "open": out["open"].astype(float),
        "high": out["high"].astype(float),
        "low": out["low"].astype(float),
        "close": out["close"].astype(float),
        "volume": out.get("volume", pd.Series(0.0, index=out.index)).astype(float),
        "spread": out.get("spread", pd.Series(0.0, index=out.index)).astype(float),
    })
    save_bars(full, args.symbol, "M1")
    print(f"  wrote {len(full):,} M1 bars -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
