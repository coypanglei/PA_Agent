"""USD high-impact event calendar → Beijing local YYYY-MM-DD blackout set.

NFP: first Friday of each month (optional JSON overrides).
FOMC / CPI: dates from config/engine/usd_event_days.json (US ET release calendar day).
FOMC also blacks out the next Beijing calendar day (statement ~14:00 ET ≈ next BJ morning).
"""
from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path

from pa_engine.config import ROOT

CALENDAR_PATH = ROOT / "config" / "engine" / "usd_event_days.json"
EventKind = str  # "nfp" | "fomc" | "cpi"


def _first_fridays(year_from: int, year_to: int) -> list[str]:
    out: list[str] = []
    for y in range(year_from, year_to + 1):
        for m in range(1, 13):
            d = dt.date(y, m, 1)
            # Monday=0 … Friday=4
            d = d + dt.timedelta(days=(4 - d.weekday()) % 7)
            out.append(d.isoformat())
    return out


def _add_days(ymd: str, n: int) -> str:
    d = dt.date.fromisoformat(ymd) + dt.timedelta(days=n)
    return d.isoformat()


@lru_cache(maxsize=1)
def _load_raw() -> dict:
    if not CALENDAR_PATH.exists():
        return {"nfp_first_friday": True, "nfp_extra": [], "nfp_skip": [], "fomc": [], "cpi": []}
    return json.loads(CALENDAR_PATH.read_text(encoding="utf-8"))


def clear_event_calendar_cache() -> None:
    _load_raw.cache_clear()
    blackout_ymd_set.cache_clear()


@lru_cache(maxsize=8)
def blackout_ymd_set(kinds: tuple[str, ...], *, year_from: int = 2024, year_to: int = 2027) -> frozenset[str]:
    """Beijing YYYY-MM-DD strings that must not take new entries."""
    raw = _load_raw()
    wanted = {k.lower() for k in kinds}
    days: set[str] = set()
    if "nfp" in wanted:
        if raw.get("nfp_first_friday", True):
            days.update(_first_fridays(year_from, year_to))
        days.update(raw.get("nfp_extra") or [])
        for x in raw.get("nfp_skip") or []:
            days.discard(x)
    if "cpi" in wanted:
        days.update(raw.get("cpi") or [])
    if "fomc" in wanted:
        for d in raw.get("fomc") or []:
            days.add(d)
            days.add(_add_days(d, 1))  # Asia session after 14:00 ET print
    return frozenset(days)


def local_ymd(ts_ms: int, tz_offset_hours: float) -> str:
    """Calendar date in the session timezone (default Beijing = UTC+8)."""
    utc = dt.datetime.fromtimestamp(ts_ms / 1000.0, tz=dt.timezone.utc)
    local = utc + dt.timedelta(hours=tz_offset_hours)
    return local.strftime("%Y-%m-%d")


def is_blackout_day(ts_ms: int, kinds: list[str] | tuple[str, ...], tz_offset_hours: float = 8.0) -> bool:
    if not kinds:
        return False
    return local_ymd(ts_ms, tz_offset_hours) in blackout_ymd_set(tuple(sorted(k.lower() for k in kinds)))
