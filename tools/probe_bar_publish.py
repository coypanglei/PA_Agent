#!/usr/bin/env python3
"""Read-only MT5 bar-publication probe: when does the terminal expose a newly closed M15 bar?

Samples copy_rates_from_pos every 0.5s and records, per call:
  now_local, call_start, dur_ms, n_rates, forming_time, last_closed_time
Writes CSV so a 100s window can be analysed later. Never places/modifies orders.
"""
from __future__ import annotations
import argparse, csv, time, sys
from pathlib import Path

import MetaTrader5 as mt5

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "logs" / "probe_bar_publish.csv"
TF = mt5.TIMEFRAME_M15
SYMBOL = "XAUUSD"
COUNT = 30001


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=100.0)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    if not mt5.initialize():
        print("init failed", mt5.last_error())
        return 1
    mt5.symbol_select(SYMBOL, True)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    new_file = not out.exists()
    fh = open(out, "a", newline="", encoding="utf-8")
    w = csv.writer(fh)
    if new_file:
        w.writerow(["now_local", "dur_ms", "n_rates", "forming", "last_closed"])
    t_end = time.time() + a.seconds
    prev = None
    while time.time() < t_end:
        t0 = time.time()
        rates = mt5.copy_rates_from_pos(SYMBOL, TF, 0, COUNT)
        dur = (time.time() - t0) * 1000
        if rates is None or len(rates) < 2:
            w.writerow([f"{t0:.3f}", f"{dur:.0f}", 0, "", ""])
            continue
        forming = int(rates[-1]["time"])
        last_closed = int(rates[-2]["time"])
        w.writerow([f"{t0:.3f}", f"{dur:.0f}", len(rates), forming, last_closed])
        fh.flush()
        if prev != last_closed:
            print(f"last_closed -> {last_closed} at {t0:.3f} (dur {dur:.0f}ms n={len(rates)})")
            prev = last_closed
        time.sleep(0.5)
    fh.close()
    mt5.shutdown()
    print("done ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
