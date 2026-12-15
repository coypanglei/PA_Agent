"""Run one backtest and save reports/backtest/<run_id>/ (report.md, report.html, trades_money.csv).

    python tools/eng_backtest.py --params v002 --period train
    python tools/eng_backtest.py --params v002 --period validate --equity 10000
    python tools/eng_backtest.py --params v001 --period 2025-01-01..2025-07-01 --set exits.tp1_r=1.5
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.api import DataSet, backtest, money_config  # noqa: E402
from pa_engine.backtest.registry import run_dir  # noqa: E402
from pa_engine.config import apply_cli_overrides, load_params  # noqa: E402


def _fmt_ts(ms: int) -> str:
    import time
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ms / 1000))


def _parse_day(s: str) -> int | None:
    try:
        import datetime as _dt
        return int(_dt.datetime.fromisoformat(s[:10]).replace(tzinfo=_dt.timezone.utc).timestamp() * 1000)
    except Exception:
        return None


def _bars_fingerprint(ts) -> str:
    """Short fingerprint of the bar timestamps actually used, so two machines can compare."""
    import numpy as np
    a = np.asarray(ts, dtype="<i8")
    h = hashlib.sha256(a.tobytes()).hexdigest()[:12]
    return f"{h}@{len(a)}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v001")
    ap.add_argument("--period", default="train", help="train | validate | holdout | all | YYYY-MM-DD..YYYY-MM-DD")
    ap.add_argument("--set", action="append", default=[], help="dotted override, e.g. exits.tp1_r=1.5")
    ap.add_argument("--no-m1", action="store_true")
    ap.add_argument("--equity", type=float, default=2700.0, help="starting account equity for the money view")
    ap.add_argument("--commission", type=float, default=0.0, help="round-turn commission per lot")
    ap.add_argument("--leverage", type=float, default=100.0, help="account leverage (demo account: 1:100)")
    args = ap.parse_args()
    p = apply_cli_overrides(load_params(args.params), args.set)
    if args.period == "holdout":
        print("WARNING: holdout run is recorded in config/engine/splits.json; only run it for a final candidate.")
    ds = DataSet.load(p.symbol, use_m1=not args.no_m1, timeframe=p.timeframe)
    print(f"data {p.symbol} {p.timeframe}: {len(ds.bars.ts)} bars "
          f"{_fmt_ts(int(ds.bars.ts[0]))} -> {_fmt_ts(int(ds.bars.ts[-1]))} "
          f"sha256={_bars_fingerprint(ds.bars.ts)}")
    if args.period not in ("train", "validate", "holdout", "all") and ".." in args.period:
        lo_ms = _parse_day(args.period.split("..")[0])
        if lo_ms is not None and int(ds.bars.ts[0]) > lo_ms + 120 * 86_400_000:
            print(f"WARNING: bars start {_fmt_ts(int(ds.bars.ts[0]))}, after the requested "
                  f"period start {args.period.split('..')[0]} -- the early history is missing from this store.")
    _, summary, run_id = backtest(ds, p, args.period,
                                  money=money_config(p, equity=args.equity, commission_per_lot=args.commission,
                                                     leverage=args.leverage))
    o, m = summary["overall"], summary["money"]
    print(f"run {run_id}: n={o['n']} win={o['win_rate']} exp={o['expectancy_r']}R total={o['total_r']}R "
          f"R/wk={o['r_per_week']} pf={o['pf']} maxDD={o['max_dd_r']}R  ({summary['runtime_s']}s)")
    print(f"money: {m['start_equity']} -> {m['end_equity']} ({m['return_pct']:+.2f}%), maxDD {m['max_dd_money']} "
          f"({m['max_dd_pct']}%), payoff {m['payoff_ratio']}, pf {m['profit_factor']}, avg lots {m['avg_lots']}, "
          f"skipped {m['skipped']}")
    print(f"actual risk/trade: p99 {m['risk_pct_p99']}% max {m['risk_pct_max']}% (>1.5x target: {m['risk_over_1_5x']}), "
          f"max open initial risk {m['max_open_risk_pct']}%, TP1 split share {m['split_share']}, "
          f"blocked {json.dumps(summary['funnel']['blocked'], ensure_ascii=False)}")
    print(f"leverage 1:{m['leverage']:.0f}: avg notional {m['avg_notional']}, avg margin {m['avg_margin']}, "
          f"max margin used {m['max_margin_used']} ({m['max_margin_pct']}%), min margin level {m['min_margin_level']}%, "
          f"effective leverage avg {m['avg_eff_leverage']}x max {m['max_eff_leverage']}x, skipped for margin {m['skipped_margin']}")
    print("by setup:", json.dumps(summary["by_setup"], ensure_ascii=False))
    print("report:", run_dir(run_id) / "report.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
