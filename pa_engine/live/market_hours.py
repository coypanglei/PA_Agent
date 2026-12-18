"""XAUUSD market-hours helpers shared by live, monitor, and start scripts."""
from __future__ import annotations

import time
from datetime import datetime, timezone


def is_weekend_closed(now_ms: int | None = None) -> bool:
    """True during the XAUUSD weekend close (Fri 21:00 UTC .. Sun 23:00 UTC).

    Covers all of Saturday and Sunday in Beijing, plus Friday night / Monday
    early morning buffer so the live loop does not thrash on a half-open feed.
    """
    ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    t = datetime.fromtimestamp(ms / 1000.0, timezone.utc)
    wd, hh = t.weekday(), t.hour  # Mon=0 .. Sun=6
    if wd == 4 and hh >= 21:
        return True
    if wd == 5:
        return True
    if wd == 6 and hh < 23:
        return True
    return False
