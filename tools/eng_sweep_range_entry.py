#!/usr/bin/env python3
"""Sweep range_fade entry modes against v038 base (engine source untouched).

Variants:
  rf_limit       entry_mode=limit (close-price limit, both sides)
  rf_market      entry_type=market at the stop plan price (both sides)
  rf_long_stop   long only, stock stop entry
  rf_long_limit  long only, close-price limit
  rf_long_market long only, market at the stop plan price
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_engine.backtest.api import DataSet, backtest, money_config  # noqa: E402
from pa_engine.backtest.compare import compare  # noqa: E402
from pa_engine.backtest.registry import period_bounds  # noqa: E402
from pa_engine.config import load_params, with_overrides  # noqa: E402
from pa_engine.llm.bundle import build_llm  # noqa: E402

SETUP = "range_fade"
PERIODS = ("train", "validate")
EQUITY = 4000.0


def market_filter(sig, ctx, i):
    if sig.setup != SETUP:
        return None
    sig.entry_type = "market"  # keep structural entry/stop; broker fills at ask/bid
    return None


def run_one(p, ds, period, extra):
    bundle = build_llm(p)
    return backtest(ds, p, period, save=False,
                    filters=bundle.filters + extra,
                    money=money_config(p, equity=EQUITY))[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--periods", nargs="*", default=list(PERIODS))
    ap.add_argument("--out", default="")
    ap.add_argument("--only", nargs="*", default=[], help="filter variant tags")
    args = ap.parse_args()

    base = load_params("v038")
    ds = DataSet.load(base.symbol)
    t0 = time.perf_counter()
    base_runs = {}
    for per in args.periods:
        base_runs[per] = backtest(ds, base, per, save=False,
                                  money=money_config(base, equity=EQUITY))[0]
    print(json.dumps({
        "variant": "v038_base",
        **{per: {"n": len(base_runs[per].trades),
                 "exp": round(float(base_runs[per].trades["r"].mean()), 4)
                 if len(base_runs[per].trades) else None}
           for per in args.periods},
    }, ensure_ascii=False), flush=True)

    variants = [
        ("rf_limit", {"setups.range_fade.entry_mode": "limit"}, []),
        ("rf_market", {}, [market_filter]),
        ("rf_long_stop", {"setups.range_fade.sides": [1]}, []),
        ("rf_long_limit", {"setups.range_fade.sides": [1], "setups.range_fade.entry_mode": "limit"}, []),
        ("rf_long_market", {"setups.range_fade.sides": [1]}, [market_filter]),
    ]
    rows = []
    for tag, ov, extra in variants:
        if args.only and tag not in args.only:
            continue
        p = with_overrides(base, ov).model_copy(update={"version": f"v038+{tag}"})
        row = {"variant": tag}
        try:
            for per in args.periods:
                res = run_one(p, ds, per, extra)
                a, b = period_bounds(per)
                c = compare(base_runs[per].trades, res.trades,
                            start_ms=a, end_ms=b, n_boot=2000)
                row[per] = {
                    "n": len(res.trades),
                    "exp": round(float(res.trades["r"].mean()), 4) if len(res.trades) else None,
                    "d_r_wk": c["r_per_week"]["diff"],
                    "ci": c["r_per_week"]["ci95"],
                    "verdict": c["verdict"],
                }
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    print(json.dumps({"elapsed_s": round(time.perf_counter() - t0, 1)}), flush=True)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"base": "v038", "equity": EQUITY,
                                   "periods": args.periods, "rows": rows},
                                  indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"saved {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
