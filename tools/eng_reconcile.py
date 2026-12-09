"""Live vs backtest reconciliation page: reports/reconcile/<params>_<since>.html.

    python tools/eng_reconcile.py --params v038 --tag v030 --since 2026-12-08
    python tools/eng_reconcile.py --params v038 --tag v030 --since 2026-12-01 --until 2026-12-08 --equity 3988

``--tag`` must match the live instance (it owns logs/engine/<tag>/events.jsonl).
``--equity`` is the account equity at the window start; under risk_basis="money"
the replay sizes and rejects orders from it, as the live broker does.

Exit code 0 = every signal matches, 2 = mismatch, 1 = no live bars in the window.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.api import money_config, symbol_spec  # noqa: E402
from pa_engine.backtest.reconcile import load_live, reconcile, render_reconcile  # noqa: E402
from pa_engine.config import ROOT, load_params  # noqa: E402
from pa_engine.live.runner import instance_paths  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v002")
    ap.add_argument("--tag", default="", help="live instance tag, e.g. v030")
    ap.add_argument("--since", required=True, help="YYYY-MM-DD (UTC)")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD (UTC), exclusive")
    ap.add_argument("--equity", type=float, default=4000.0, help="account equity at the window start")
    ap.add_argument("--no-m1", action="store_true")
    args = ap.parse_args()
    start = int(pd.Timestamp(args.since, tz="UTC").timestamp() * 1000)
    end = int(pd.Timestamp(args.until, tz="UTC").timestamp() * 1000) if args.until else None
    p = load_params(args.params)
    events = instance_paths(args.tag)["events"]
    live = load_live(events, p.version, start, end)
    if not live.bars:
        print(f"no live bars for {p.version} since {args.since} in {events}")
        return 1
    rec = reconcile(p, live, symbol_spec(p.symbol), money_config(p, equity=args.equity), use_m1=not args.no_m1)
    tag = f"{args.tag}_" if args.tag else ""
    out = ROOT / "reports" / "reconcile" / f"{tag}{p.version}_{args.since}{'_' + args.until if args.until else ''}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_reconcile(p, rec), encoding="utf-8")
    bad = rec["signals"][rec["signals"]["状态"] != "一致"] if len(rec["signals"]) else rec["signals"]
    print(f"bars {rec['live_bars']}  signals {len(rec['signals'])}  mismatched {len(bad)}  "
          f"trades live {len(rec['live_trades_list'])} / backtest {len(rec['bt_trades'])}  "
          f"R live {rec['live_r']:+.2f} / bt {rec['bt_r']:+.2f}")
    if len(bad):
        print(bad.to_string(index=False))
    print("page:", out)
    print("RECONCILE", "OK" if rec["signals_ok"] else "MISMATCH")
    return 0 if rec["signals_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
