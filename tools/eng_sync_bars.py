"""Fill holes in data/history/<SYMBOL>_<TF>.parquet from the running MT5 terminal.

Insert-only: existing bars (CSV imports included) are never overwritten.
MT5 keeps ~15 months of M15 and ~3.5 months of M1, so sync before that window
closes or the gap is gone for good.

    python tools/eng_sync_bars.py --symbol XAUUSD
    python tools/eng_sync_bars.py --symbol XAUUSD --tf M15 M1 --full
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.data.mt5_history import fetch_symbol_spec  # noqa: E402
from pa_engine.data.store import bars_path, load_df, load_spec, save_spec  # noqa: E402
from pa_engine.data.sync import sync_bars  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--tf", nargs="+", default=["M15", "M1"])
    ap.add_argument("--full", action="store_true",
                    help="scan the whole MT5 window (default: only bars newer than the store)")
    args = ap.parse_args()
    import MetaTrader5 as mt5

    if not mt5.initialize():
        print(f"MT5 initialize failed: {mt5.last_error()}")
        return 1
    try:
        mt5.symbol_select(args.symbol, True)
        try:
            spec = load_spec(args.symbol)
        except (OSError, ValueError, KeyError):
            spec = fetch_symbol_spec(mt5, args.symbol)
            save_spec(spec)
        for tf in args.tf:
            before = bars_path(args.symbol, tf)
            n0 = len(load_df(args.symbol, tf)) if before.exists() else 0
            res = sync_bars(mt5, args.symbol, tf, spec, full=args.full)
            after = load_df(args.symbol, tf)
            first = time.strftime("%Y-%m-%d %H:%M", time.gmtime(res["first"] / 1000)) if res.get("first") else "-"
            last = time.strftime("%Y-%m-%d %H:%M", time.gmtime(res["last"] / 1000)) if res.get("last") else "-"
            tip = f"  STORE ENDS {time.strftime('%Y-%m-%d %H:%M', time.gmtime(int(after.ts.max()) / 1000))} UTC"
            print(f"{args.symbol} {tf}: had {n0}, added {res['added']} ({first} .. {last}), "
                  f"now {len(after)}{tip}" + ("  GAP LOST" if res["gap_lost"] else ""))
            print(f"  -> {bars_path(args.symbol, tf)}")
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
