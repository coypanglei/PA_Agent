"""Download / update XAUUSD history from MT5 into data/history and (first time) fix the splits.

    python tools/eng_fetch_history.py                # M1 + M15 + H1
    python tools/eng_fetch_history.py --resplit      # recompute train/validate/holdout
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.registry import SPLIT_FILE, make_splits, save_splits  # noqa: E402
from pa_engine.data.mt5_history import fetch_and_store  # noqa: E402
from pa_engine.data.quality import check_bars, dense_start_ms  # noqa: E402
from pa_engine.data.store import HISTORY_DIR, TF_MS  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--tf", nargs="+", default=["M1", "M15", "H1"])
    ap.add_argument("--resplit", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    dfs = fetch_and_store(args.symbol, args.tf)
    dense = int(dense_start_ms(dfs["M15"], TF_MS["M15"])) if "M15" in dfs else None
    quality = {tf: check_bars(df[df["ts"] >= dense] if dense and tf != "M1" else df, TF_MS[tf]) for tf, df in dfs.items()}
    if dense:
        quality["M15"]["dense_start"] = dense
    (HISTORY_DIR / "data_quality.json").write_text(json.dumps(quality, indent=2), encoding="utf-8")
    print(json.dumps({tf: {k: q[k] for k in ("bars", "first", "last", "unexpected_gaps")} for tf, q in quality.items()}, indent=2))
    if "M15" in dfs and (args.resplit or not SPLIT_FILE.exists()):
        m15 = dfs["M15"]
        splits = make_splits(quality["M15"]["dense_start"], int(m15["ts"].iloc[-1]))
        save_splits(splits)
        print("splits:", json.dumps(splits))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
