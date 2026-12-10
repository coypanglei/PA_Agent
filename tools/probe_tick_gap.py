#!/usr/bin/env python3
"""Did MT5 have ticks right after each delayed bar close? (read-only)"""
from __future__ import annotations
import sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pa_engine.data.store import load_df  # noqa: E402

m1 = load_df("XAUUSD", "M1")
m1["dt"] = pd.to_datetime(m1["ts"], unit="ms") + pd.Timedelta(hours=8)

CASES = [
    ("11:45 close, eval 11:46:18 (78s)", "2026-12-10 11:44:00", "2026-12-10 11:48:00"),
    ("13:15 close, eval 13:15:10 (10s)", "2026-12-10 13:14:00", "2026-12-10 13:17:00"),
    ("14:15 close, eval 14:15:26 (27s)", "2026-12-10 14:14:00", "2026-12-10 14:17:00"),
    ("15:30 close, eval 15:30:13 (13s)", "2026-12-10 15:29:00", "2026-12-10 15:32:00"),
    ("normal: 12:00 close, eval 12:00:04", "2026-12-10 11:59:00", "2026-12-10 12:02:00"),
]
for label, a, b in CASES:
    w = m1[(m1["dt"] >= a) & (m1["dt"] < b)]
    print(f"\n=== {label} ===")
    print(f"  M1 bars in [{a}, {b}): {len(w)}")
    if len(w):
        for _, r in w.iterrows():
            print(f"    {r['dt']:%H:%M} vol={int(r['volume'])} close={r['close']}")
    else:
        print("    NO BARS - no ticks in this window")
