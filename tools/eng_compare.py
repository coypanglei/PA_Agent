"""Compare two params versions on the same period (fresh runs, saved to reports/backtest/compare_*).

    python tools/eng_compare.py v001 v002 --period validate
    python tools/eng_compare.py v001 v001 --period train --set-b exits.tp1_r=1.5
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.api import DataSet, backtest  # noqa: E402
from pa_engine.backtest.compare import compare, render_compare  # noqa: E402
from pa_engine.backtest.registry import REPORTS_DIR, period_bounds  # noqa: E402
from pa_engine.config import apply_cli_overrides, load_params  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--period", default="validate")
    ap.add_argument("--set-a", action="append", default=[])
    ap.add_argument("--set-b", action="append", default=[])
    args = ap.parse_args()
    pa = apply_cli_overrides(load_params(args.a), args.set_a)
    pb = apply_cli_overrides(load_params(args.b), args.set_b)
    ds = DataSet.load(pa.symbol)
    ra, _, id_a = backtest(ds, pa, args.period)
    rb, _, id_b = backtest(ds, pb, args.period)
    start, end = period_bounds(args.period)
    c = compare(ra.trades, rb.trades, start_ms=start, end_ms=end)
    c["runs"] = {"a": id_a, "b": id_b}
    md = render_compare(pa.version, pb.version, c)
    out = REPORTS_DIR / f"compare_{time.strftime('%Y%m%d-%H%M%S')}_{args.period.replace('..', '_')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "compare.json").write_text(json.dumps(c, indent=2), encoding="utf-8")
    (out / "compare.md").write_text(md, encoding="utf-8")
    print(md)
    print("saved:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
