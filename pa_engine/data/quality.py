"""Bar data quality checks and the dense-history start point."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

_DAY_MS = 86_400_000


def _iso(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")


def dense_start_ms(df: pd.DataFrame, tf_ms: int, *, min_fill: float = 0.7) -> int:
    """First month after which every calendar month has >= min_fill of a full month's bar count
    (90th percentile, because brokers keep years of sparse history before the dense part)."""
    ts = df["ts"].to_numpy(np.int64)
    months = pd.to_datetime(ts, unit="ms", utc=True).strftime("%Y-%m")
    counts = pd.Series(1, index=months).groupby(level=0).sum()
    full = counts.iloc[:-1] if len(counts) > 1 else counts
    threshold = float(np.percentile(full.to_numpy(), 90)) * min_fill
    start_month = counts.index[0]
    for month in counts.index[:-1]:
        if counts[month] < threshold:
            start_month = None
        elif start_month is None:
            start_month = month
    start_month = start_month or counts.index[-1]
    return int(pd.Timestamp(start_month + "-01", tz="UTC").timestamp() * 1000)


def check_bars(df: pd.DataFrame, tf_ms: int) -> dict:
    ts = df["ts"].to_numpy(np.int64)
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    gaps = np.diff(ts)
    weekdays = pd.to_datetime(ts[:-1], unit="ms", utc=True).weekday.to_numpy()
    long_gap = gaps > 3 * tf_ms
    # Weekend closes (Fri->Sun/Mon) and the daily rollover pause are expected.
    weekend = (weekdays == 4) & (gaps <= 3 * _DAY_MS)
    rollover = gaps <= 2 * 3_600_000
    bad_gap = long_gap & ~weekend & ~rollover
    report = {
        "bars": int(len(ts)),
        "first": _iso(int(ts[0])) if len(ts) else None,
        "last": _iso(int(ts[-1])) if len(ts) else None,
        "duplicates": int((gaps == 0).sum()),
        "unsorted": int((gaps < 0).sum()),
        "ohlc_violations": int(((h < np.maximum(o, c)) | (l > np.minimum(o, c)) | (h < l)).sum()),
        "unexpected_gaps": int(bad_gap.sum()),
        "largest_unexpected_gaps": [
            {"from": _iso(int(ts[i])), "hours": round(float(gaps[i]) / 3_600_000, 1)}
            for i in np.argsort(-np.where(bad_gap, gaps, 0))[:10]
            if bad_gap[i]
        ],
        "spread_median": float(np.median(df["spread"])) if len(df) else None,
        "spread_p99": float(np.percentile(df["spread"], 99)) if len(df) else None,
    }
    return report
