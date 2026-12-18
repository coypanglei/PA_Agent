"""Keep the parquet bar store complete from the running MT5 terminal.

Insert-only: bars already in the store (imported CSV history included) are never
overwritten; only timestamps the store lacks are added. MT5 keeps roughly 15
months of M15 and 3.5 months of M1, so a gap is recoverable only if the store is
synced within that time; ``gap_lost`` reports when it was not.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import pandas as pd

from pa_engine.data.file_lock import file_lock
from pa_engine.data.mt5_history import rates_to_df
from pa_engine.data.store import COLUMNS, TF_MS, SymbolSpec, bars_path, load_df, save_bars

logger = logging.getLogger(__name__)

MAX_BARS = 99_999  # per copy_rates_from_pos call


def _last_ts(path: Path) -> int | None:
    if not path.exists():
        return None
    ts = pd.read_parquet(path, columns=["ts"])["ts"]
    return int(ts.max()) if len(ts) else None


def sync_bars(mt5, symbol: str, tf: str, spec: SymbolSpec, *, full: bool = False, root: Path | None = None) -> dict:
    """Add closed MT5 bars missing from the store.

    ``full`` scans the whole MT5 history (fills holes anywhere, e.g. after downtime);
    otherwise only the bars since the newest stored one are fetched.
    """
    path = bars_path(symbol, tf, root)
    tf_ms = TF_MS[tf]
    last = _last_ts(path)
    if full or last is None:
        n = MAX_BARS
    else:
        n = min(MAX_BARS, int((time.time() * 1000 - last) // tf_ms) + 3)
    out = {"symbol": symbol, "tf": tf, "added": 0, "gap_lost": False}
    if n <= 1:
        return out
    rates = mt5.copy_rates_from_pos(symbol, getattr(mt5, f"TIMEFRAME_{tf}"), 0, n)
    new = rates_to_df(rates, spec.point)
    if not len(new):
        return out
    # Fetch outside the lock, then re-read inside it. A competing merge or sync
    # may have inserted timestamps while MT5 was being queried. Existing rows
    # always win here, unlike merge_save which intentionally keeps incoming rows.
    with file_lock(path):
        old = load_df(symbol, tf, root) if path.exists() else pd.DataFrame(columns=COLUMNS)
        add = new[~new["ts"].isin(old["ts"])]
        if len(add):
            save_bars(pd.concat([old, add], ignore_index=True), symbol, tf, root)
            out.update(added=int(len(add)), first=int(add["ts"].min()), last=int(add["ts"].max()))
    # MT5 no longer has the bars right after our newest one: that stretch is gone for good.
    out["gap_lost"] = last is not None and int(new["ts"].min()) > last + tf_ms and int(new["ts"].min()) - last > 3 * 86_400_000
    if out["added"] or out["gap_lost"]:
        logger.info("bar sync %s", out)
    return out
