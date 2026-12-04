"""Broker server time <-> real UTC.

MT5 bar/tick/deal times are broker-server wall clock encoded as epoch seconds.
TMGM (and most "New York close" brokers) run UTC+2 in winter and UTC+3 while
US daylight saving is in effect, so server midnight == 17:00 New York.
"""
from __future__ import annotations

import datetime as dt

import numpy as np

_HOUR_MS = 3_600_000


def _us_dst_bounds_utc(year: int) -> tuple[int, int]:
    """US DST: 2nd Sunday of March 02:00 local (07:00 UTC) .. 1st Sunday of Nov 02:00 local (06:00 UTC)."""
    march = dt.datetime(year, 3, 1, tzinfo=dt.timezone.utc)
    second_sunday = march + dt.timedelta(days=(6 - march.weekday()) % 7 + 7)
    nov = dt.datetime(year, 11, 1, tzinfo=dt.timezone.utc)
    first_sunday = nov + dt.timedelta(days=(6 - nov.weekday()) % 7)
    start = second_sunday.replace(hour=7)
    end = first_sunday.replace(hour=6)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def ny_close_offset_hours_utc(utc_ms: int) -> int:
    year = dt.datetime.fromtimestamp(utc_ms / 1000, dt.timezone.utc).year
    start, end = _us_dst_bounds_utc(year)
    return 3 if start <= utc_ms < end else 2


def server_ms_to_utc_ms(server_ms: np.ndarray) -> np.ndarray:
    """Vectorised conversion. Uses the offset valid at (server_ms - 2h), which is
    unambiguous except inside the one transition hour each year."""
    server_ms = np.asarray(server_ms, dtype=np.int64)
    approx_utc = server_ms - 2 * _HOUR_MS
    if approx_utc.size == 0:
        return approx_utc
    lo = dt.datetime.fromtimestamp(int(approx_utc.min()) / 1000, dt.timezone.utc).year
    hi = dt.datetime.fromtimestamp(int(approx_utc.max()) / 1000, dt.timezone.utc).year
    in_dst = np.zeros(approx_utc.shape, dtype=bool)
    for year in range(lo, hi + 1):
        start, end = _us_dst_bounds_utc(year)
        in_dst |= (approx_utc >= start) & (approx_utc < end)
    return np.where(in_dst, server_ms - 3 * _HOUR_MS, approx_utc)


def utc_ms_to_server_ms(utc_ms: int) -> int:
    return int(utc_ms) + ny_close_offset_hours_utc(int(utc_ms)) * _HOUR_MS
