#!/usr/bin/env python3
"""Passive monitor: distinguishes "engine stalled" from "MT5 bar published late".

Zero engine changes. Every --interval seconds it samples, independently of the engine:
  1. engine health.json mtime  -> is the live loop still cycling?
  2. one copy_rates_from_pos   -> how long does an MT5 call take, which bar is newest?
  3. tail of live.log          -> did the engine log a bar event?

Correlating the three at a bar close tells you which hypothesis holds:
  * MT5 shows the bar at +1s, engine logs it at +78s, health frozen  -> ENGINE STALLED
  * MT5 itself has no new bar until +78s                             -> DATA LATE
  * MT5 shows bar at +1s, health keeps ticking, engine logs at +78s  -> loop alive but
                                                                        not calling rates
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEALTH = ROOT / "logs" / "engine" / "v030" / "health.json"
LIVE = ROOT / "logs" / "engine" / "live.log"
SYMBOL = "XAUUSD"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=900.0)
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--out", default=str(ROOT / "logs" / "monitor_stall.csv"))
    a = ap.parse_args()

    import MetaTrader5 as mt5

    if not mt5.initialize():
        print("MT5 init failed", mt5.last_error(), file=sys.stderr)
        return 1
    mt5.symbol_select(SYMBOL, True)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    new = not out.exists()
    fh = open(out, "a", newline="", encoding="utf-8")
    w = csv.writer(fh)
    if new:
        w.writerow(["now", "health_mtime", "health_age_s", "rates_ms", "n_rates",
                    "last_closed", "engine_last_bar", "last_log_line"])

    t_end = time.time() + a.seconds
    last_size = 0
    last_line = ""
    while time.time() < t_end:
        now = time.time()

        try:
            st = HEALTH.stat()
            hm, age = st.st_mtime, round(now - st.st_mtime, 1)
            eng_bar = json.loads(HEALTH.read_text(encoding="utf-8")).get("last_bar_ts")
        except Exception:  # noqa: BLE001
            hm, age, eng_bar = 0.0, -1.0, None

        t0 = time.time()
        rates = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M15, 0, 3)
        dur = round((time.time() - t0) * 1000)
        if rates is None:
            # Terminal restarted or connection dropped: re-attach instead of
            # silently recording empty samples for hours.
            try:
                mt5.shutdown()
            except Exception:  # noqa: BLE001
                pass
            mt5.initialize()
            mt5.symbol_select(SYMBOL, True)
            rates = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M15, 0, 3)
            dur = round((time.time() - t0) * 1000)
        last_closed = int(rates[-2]["time"]) if rates is not None and len(rates) > 1 else None

        try:
            sz = LIVE.stat().st_size
            if sz != last_size:
                with open(LIVE, encoding="utf-8", errors="replace") as fh2:
                    fh2.seek(max(0, sz - 4000))
                    lines = [ln for ln in fh2.read().splitlines() if ln.strip()]
                if lines:
                    last_line = lines[-1][:120]
                last_size = sz
        except OSError:
            pass

        w.writerow([round(now, 3), round(hm, 3), age, dur,
                    len(rates) if rates is not None else 0,
                    last_closed, eng_bar, last_line])
        fh.flush()
        time.sleep(max(0.0, a.interval - (time.time() - now)))

    fh.close()
    mt5.shutdown()
    print("done ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
