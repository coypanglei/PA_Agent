"""Run one backtest and save reports/backtest/<run_id>/.

    python tools/eng_backtest.py --params v001 --period train
    python tools/eng_backtest.py --params v001 --period 2025-01-01..2025-07-01 --set exits.tp1_r=1.5
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.api import DataSet, backtest  # noqa: E402
from pa_engine.config import apply_cli_overrides, load_params  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v001")
    ap.add_argument("--period", default="train", help="train | validate | holdout | all | YYYY-MM-DD..YYYY-MM-DD")
    ap.add_argument("--set", action="append", default=[], help="dotted override, e.g. exits.tp1_r=1.5")
    ap.add_argument("--no-m1", action="store_true")
    args = ap.parse_args()
    p = apply_cli_overrides(load_params(args.params), args.set)
    if args.period == "holdout":
        print("WARNING: holdout run is recorded in config/engine/splits.json; only run it for a final candidate.")
    ds = DataSet.load(p.symbol, use_m1=not args.no_m1)
    _, summary, run_id = backtest(ds, p, args.period)
    o = summary["overall"]
    print(f"run {run_id}: n={o['n']} win={o['win_rate']} exp={o['expectancy_r']}R total={o['total_r']}R "
          f"R/wk={o['r_per_week']} pf={o['pf']} maxDD={o['max_dd_r']}R  ({summary['runtime_s']}s)")
    print("by setup:", json.dumps(summary["by_setup"], ensure_ascii=False))
    print("report:", Path("reports/backtest") / run_id / "report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
