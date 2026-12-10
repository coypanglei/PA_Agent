#!/usr/bin/env python3
"""External sweep: re-enable disabled setups in long-only mode, stop vs market entry.

Does NOT modify pa_engine source. Market entry is applied by a signal filter
appended after build_llm()'s filters, mirroring how DowntrendWideLongFilter
mutates signals in place before placement.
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

SETUPS = ("trend_pullback", "breakout_retest", "squeeze_breakout")
PERIODS = ("train", "validate")
EQUITY = 4000.0


def market_filter(setup: str, dw_only: bool):
    """Flip entry_type to market after the built-in filters have run."""
    def _flt(sig, ctx, i):
        if sig.setup != setup:
            return None
        if dw_only and "dw_stop_atr" not in sig.meta:
            return None
        sig.entry_type = "market"
        return None
    return _flt


def run_one(p, ds, period, extra):
    bundle = build_llm(p)
    return backtest(ds, p, period, save=False,
                    filters=bundle.filters + extra,
                    money=money_config(p, equity=EQUITY))[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="one variant only, for timing")
    ap.add_argument("--setups", nargs="*", default=list(SETUPS))
    ap.add_argument("--periods", nargs="*", default=list(PERIODS))
    ap.add_argument("--out", default="")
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

    rows = []
    for s in args.setups:
        variants = [
            ("both_stop", False, False, False),
            ("long_stop", True, False, False),
            ("long_market", True, True, False),
            ("long_market_dw", True, True, True),
        ]
        for tag, long_only, market, dw_only in variants:
            ov = {
                f"setups.{s}.enabled": True,
                "big_cycle.htf_setups": ["range_fade", "failed_breakout", s],
            }
            if long_only:
                ov[f"setups.{s}.sides"] = [1]
            p = with_overrides(base, ov).model_copy(
                update={"version": f"v038+{s}_{tag}"})
            extra = [market_filter(s, dw_only)] if market else []
            row = {"variant": f"{s}_{tag}"}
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
            if args.quick:
                break
        if args.quick:
            break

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
