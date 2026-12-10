#!/usr/bin/env python3
"""Bar evaluation delay profile from logs/engine/<tag>/events.jsonl (read-only)."""
from __future__ import annotations
import json, sys, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = sys.argv[1] if len(sys.argv) > 1 else "v030"
TF_MS = 900_000
ev = ROOT / "logs" / "engine" / TAG / "events.jsonl"

rows = []
for line in ev.read_text(encoding="utf-8").splitlines():
    try:
        r = json.loads(line)
    except ValueError:
        continue
    if r.get("kind") != "bar":
        continue
    expected = int(r["bar_ts"]) + TF_MS
    rows.append({"ts": int(r["ts"]), "bar_ts": int(r["bar_ts"]), "delay_s": round((int(r["ts"]) - expected) / 1000, 1)})

def loc(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%m-%d %H:%M:%S")

print(f"total bar events: {len(rows)}")
top = sorted(rows, key=lambda r: -r["delay_s"])[:20]
print("\ntop delays (bar close -> evaluated):")
for r in top:
    print(f"  close {loc(r['bar_ts'] + TF_MS)}  eval {loc(r['ts'])}  delay {r['delay_s']:>7.1f}s")

buckets = {"<=3s": 0, "3-10s": 0, "10-30s": 0, "30-90s": 0, ">90s": 0}
for r in rows:
    d = r["delay_s"]
    if d <= 3: buckets["<=3s"] += 1
    elif d <= 10: buckets["3-10s"] += 1
    elif d <= 30: buckets["10-30s"] += 1
    elif d <= 90: buckets["30-90s"] += 1
    else: buckets[">90s"] += 1
print("\ndelay buckets:", json.dumps(buckets, ensure_ascii=False))

print("\nlast 30 bar events:")
for r in rows[-30:]:
    print(f"  close {loc(r['bar_ts'] + TF_MS)}  delay {r['delay_s']:>7.1f}s")
