"""Rescale PA signals to target RR and run KhQuant full backtest for each (no LLM)."""
from __future__ import annotations

import argparse
import csv
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KH_ROOT = ROOT.parent.parent / "CSkhQuant-main" / "CSkhQuant-main"
DATA_DIR = KH_ROOT / "strategies" / "data"
KH_CONFIG = KH_ROOT / "strategies" / "【PA】159607_15m信号_5m回放.kh"

sys.path.insert(0, str(ROOT))
from pa_agent.backtest.rr_rescale import rescale_stop_for_target_rr  # noqa: E402


def _write_rescaled_csv(inp: Path, out: Path, target_rr: float, tick: float) -> None:
    with inp.open("r", encoding="utf-8-sig", newline="") as f_in, out.open(
        "w", encoding="utf-8-sig", newline=""
    ) as f_out:
        reader = csv.DictReader(f_in)
        writer = csv.DictWriter(f_out, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            ot = (row.get("order_type") or "").strip()
            if ot in ("限价单", "突破单", "市价单"):
                try:
                    entry = float(row.get("entry_price") or 0)
                    tp = float(row.get("take_profit_price") or 0)
                    sl = float(row.get("stop_loss_price") or 0)
                    if entry > 0 and tp > 0 and sl > 0:
                        new_sl = rescale_stop_for_target_rr(
                            entry, tp, sl, row.get("order_direction", ""), target_rr, tick=tick
                        )
                        if new_sl is not None:
                            row = dict(row)
                            row["stop_loss_price"] = new_sl
                except ValueError:
                    pass
            writer.writerow(row)


def _latest_result_dir(*, after_ts: float | None = None) -> Path | None:
    root = KH_ROOT / "backtest_results"
    if not root.is_dir():
        return None
    dirs = [p for p in root.iterdir() if p.is_dir()]
    if after_ts is not None:
        dirs = [p for p in dirs if p.stat().st_mtime >= after_ts - 0.5]
    if not dirs:
        return None
    return max(dirs, key=lambda p: p.stat().st_mtime)


def _run_kh(csv_path: Path, *, quiet: bool) -> Path | None:
    env = os.environ.copy()
    env["PA_SIGNALS_CSV"] = str(csv_path.resolve())
    env.setdefault("NO_PROXY", "127.0.0.1,localhost")
    cmd = [
        sys.executable,
        str(KH_ROOT / "kh.py"),
        "run",
        str(KH_CONFIG),
        "--data-root",
        "D:/duckdata",
        "--no-open",
        "-q",
    ]
    t0 = __import__("time").time()
    proc = subprocess.run(
        cmd,
        cwd=str(KH_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        if not quiet:
            print(out[-4000:], file=sys.stderr)
        return None
    result = _latest_result_dir(after_ts=t0)
    if result is None:
        m = re.search(r"backtest_results[\\/]([^\s\"']+)", out)
        if m:
            result = KH_ROOT / "backtest_results" / m.group(1)
    return result if result and result.is_dir() else None


def _read_summary(result_dir: Path) -> dict[str, str]:
    p = result_dir / "summary.csv"
    if not p.is_file():
        return {}
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        row = next(csv.DictReader(f), {})
    return dict(row)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--csv", default=str(DATA_DIR / "pa_signals_159607.csv"))
    ap.add_argument("--rr-min", type=float, default=1.0)
    ap.add_argument("--rr-max", type=float, default=1.5)
    ap.add_argument("--rr-step", type=float, default=0.1)
    ap.add_argument("--tick", type=float, default=0.001)
    ap.add_argument("--out-csv", default=str(ROOT / "backtest_results" / "kh_rr_sweep_159607.csv"))
    args = ap.parse_args()

    inp = Path(args.csv)
    if not inp.is_file():
        print(f"Missing {inp}", file=sys.stderr)
        return 2
    if not KH_CONFIG.is_file():
        print(f"Missing {KH_CONFIG}", file=sys.stderr)
        return 2

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rr = args.rr_min
    targets: list[float] = []
    while rr <= args.rr_max + 1e-9:
        targets.append(round(rr, 2))
        rr += args.rr_step

    rows: list[dict] = []
    print(f"KhQuant RR sweep  {targets[0]}..{targets[-1]}  (long-only via strategy short_mode=skip)")
    print(f"{'RR':>5}  {'return%':>8}  {'maxDD%':>8}  {'final':>10}  result_dir")
    print("-" * 72)

    for t in targets:
        tag = f"{t:.2f}".replace(".", "_")
        scaled = DATA_DIR / f"pa_signals_159607_rr_{tag}.csv"
        _write_rescaled_csv(inp, scaled, t, args.tick)
        result_dir = _run_kh(scaled, quiet=True)
        if result_dir is None:
            print(f"{t:5.2f}  FAILED (no result dir)")
            continue
        sm = _read_summary(result_dir)
        row = {
            "target_rr": t,
            "total_return_pct": sm.get("total_return", ""),
            "annual_return_pct": sm.get("annual_return", ""),
            "max_drawdown_pct": sm.get("max_drawdown", ""),
            "final_capital": sm.get("final_capital", ""),
            "init_capital": sm.get("init_capital", ""),
            "trade_days": sm.get("trade_days", ""),
            "result_dir": str(result_dir),
            "signals_csv": str(scaled),
        }
        rows.append(row)
        tr = sm.get("total_return", "")
        dd = sm.get("max_drawdown", "")
        fin = sm.get("final_capital", "")
        try:
            tr_f = float(tr)
            dd_f = float(dd)
            print(f"{t:5.2f}  {tr_f:+8.2f}  {dd_f:8.2f}  {float(fin):10.2f}  {result_dir.name}")
        except (TypeError, ValueError):
            print(f"{t:5.2f}  (parse err)  {result_dir.name}")

    out_path = Path(args.out_csv)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if rows:
        with out_path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\nSummary table: {out_path}")

    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
