"""Write a copy of PA signals CSV with stops rescaled to a target RR (entry/TP unchanged)."""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.rr_rescale import rescale_stop_for_target_rr  # noqa: E402
from pa_agent.util.trade_metrics import is_long_direction  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--target-rr", type=float, required=True)
    ap.add_argument("--tick", type=float, default=0.001)
    args = ap.parse_args()

    inp = Path(args.inp)
    out = Path(args.out)
    if not inp.is_file():
        print(f"not found: {inp}", file=sys.stderr)
        return 2

    changed = 0
    with inp.open("r", encoding="utf-8-sig", newline="") as f_in, out.open(
        "w", encoding="utf-8-sig", newline=""
    ) as f_out:
        reader = csv.DictReader(f_in)
        if not reader.fieldnames:
            return 1
        writer = csv.DictWriter(f_out, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            ot = (row.get("order_type") or "").strip()
            if ot not in ("限价单", "突破单", "市价单"):
                writer.writerow(row)
                continue
            try:
                entry = float(row.get("entry_price") or 0)
                tp = float(row.get("take_profit_price") or 0)
                sl = float(row.get("stop_loss_price") or 0)
            except ValueError:
                writer.writerow(row)
                continue
            if entry <= 0 or tp <= 0 or sl <= 0:
                writer.writerow(row)
                continue
            new_sl = rescale_stop_for_target_rr(
                entry, tp, sl, row.get("order_direction", ""), args.target_rr, tick=args.tick
            )
            if new_sl is not None and abs(new_sl - sl) > 1e-9:
                row = dict(row)
                row["stop_loss_price"] = new_sl
                changed += 1
            writer.writerow(row)

    print(f"Wrote {out}  (stops rescaled: {changed}, target_rr={args.target_rr})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
