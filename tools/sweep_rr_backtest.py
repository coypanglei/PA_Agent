"""Sweep target RR on fixed PA signals (no LLM re-run): entry/TP unchanged, stop rescaled.

Example::

    python tools/sweep_rr_backtest.py ^
      --csv "..\\CSkhQuant-main\\...\\pa_signals_159607.csv" ^
      --duckdata D:/duckdata --code 159607.SZ ^
      --long-only --rr-min 1.0 --rr-max 1.5 --rr-step 0.1
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.history import (  # noqa: E402
    decision_ms_local,
    forward_closed_bars,
    index_at_or_before,
)
from pa_agent.backtest.rr_rescale import rescale_stop_for_target_rr  # noqa: E402
from pa_agent.backtest.simulator import TradeOutcome, simulate_trade_on_bars  # noqa: E402
from pa_agent.backtest.trade_records import load_trade_signals_from_csv  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
import run_backtest as rb  # noqa: E402


def _is_long(text: str) -> bool:
    return rb._is_long_direction(text)


def _simulate_csv(
    signals,
    asc,
    target_rr: float,
    *,
    long_only: bool,
    max_fill_bars: int,
    tick: float,
) -> dict[str, float | int]:
    resolved = 0
    wins = 0
    sum_r = 0.0
    skipped_geom = 0
    for sig in signals:
        if long_only and not _is_long(sig.order_direction):
            continue
        ot = (sig.order_type or "").strip()
        if ot in ("不下单", "no_order", ""):
            continue
        entry = sig.entry_price
        tp = sig.take_profit_price
        sl = sig.stop_loss_price
        if entry is None or tp is None or sl is None:
            continue
        new_sl = rescale_stop_for_target_rr(
            float(entry), float(tp), float(sl), sig.order_direction, target_rr, tick=tick
        )
        if new_sl is None:
            skipped_geom += 1
            new_sl = float(sl)

        ts_ms = decision_ms_local(sig.record_time)
        idx = index_at_or_before(asc, ts_ms)
        if idx is None:
            continue
        fwd = forward_closed_bars(asc, after_index=idx)
        if not fwd:
            continue
        sim = simulate_trade_on_bars(
            order_type=sig.order_type,
            direction=sig.order_direction,
            entry=float(entry),
            stop=float(new_sl),
            take_profit=float(tp),
            forward_bars=fwd,
            max_bars_to_fill=max_fill_bars,
        )
        if sim.pnl_r is None:
            continue
        if sim.outcome not in (TradeOutcome.STOP, TradeOutcome.TARGET, TradeOutcome.OPEN):
            continue
        resolved += 1
        sum_r += float(sim.pnl_r)
        if sim.pnl_r > 0:
            wins += 1

    win_pct = (100.0 * wins / resolved) if resolved else 0.0
    return {
        "target_rr": target_rr,
        "resolved": resolved,
        "wins": wins,
        "win_pct": win_pct,
        "sum_r": sum_r,
        "skipped_geom": skipped_geom,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--duckdata", default=r"D:\duckdata")
    ap.add_argument("--code", default="159607.SZ")
    ap.add_argument("--duck-start", default="20250201")
    ap.add_argument("--duck-end", default="20260429")
    ap.add_argument("--exec-timeframe", default="5m")
    ap.add_argument("--long-only", action="store_true")
    ap.add_argument("--max-fill-bars", type=int, default=96)
    ap.add_argument("--tick", type=float, default=0.001)
    ap.add_argument("--rr-min", type=float, default=1.0)
    ap.add_argument("--rr-max", type=float, default=1.5)
    ap.add_argument("--rr-step", type=float, default=0.1)
    ap.add_argument("--out-csv", type=str, default="", help="optional summary table path")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_file():
        print(f"CSV not found: {csv_path}", file=sys.stderr)
        return 2

    signals = load_trade_signals_from_csv(csv_path)
    asc = rb._load_bars_duckdb(
        args.duckdata,
        args.code,
        timeframe=args.exec_timeframe,
        start=args.duck_start,
        end=args.duck_end,
    )
    if len(asc) < 20:
        print("Too few bars", file=sys.stderr)
        return 1

    rr = args.rr_min
    targets: list[float] = []
    while rr <= args.rr_max + 1e-9:
        targets.append(round(rr, 4))
        rr += args.rr_step

    print(
        f"Signals: {csv_path.name}  bars={len(asc)} exec={args.exec_timeframe} "
        f"long_only={args.long_only}  RR sweep {targets[0]}..{targets[-1]} step={args.rr_step}"
    )
    print(f"{'RR':>5}  {'trades':>6}  {'win%':>7}  {'sum_R':>8}  {'geom_skip':>9}")
    print("-" * 44)

    rows: list[dict] = []
    for t in targets:
        m = _simulate_csv(
            signals,
            asc,
            t,
            long_only=args.long_only,
            max_fill_bars=args.max_fill_bars,
            tick=args.tick,
        )
        rows.append(m)
        print(
            f"{m['target_rr']:5.2f}  {m['resolved']:6d}  {m['win_pct']:6.1f}%  "
            f"{m['sum_r']:+8.2f}  {m['skipped_geom']:9d}"
        )

    if args.out_csv:
        out = Path(args.out_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\nWrote {out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
