"""Poll backtest desk until compare walk finishes."""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import datetime


def get() -> dict:
    with urllib.request.urlopen("http://127.0.0.1:8765/api/report", timeout=20) as r:
        return json.load(r)


def post_compare(steps: int) -> None:
    req = urllib.request.Request(
        "http://127.0.0.1:8765/api/walk",
        data=json.dumps({"layer": "compare", "steps": steps}).encode(),
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=20).read()


def main() -> int:
    steps = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    for _ in range(120):
        d = get()
        if d.get("status") in ("done", "error"):
            break
        time.sleep(1)
    else:
        print("boot timeout", flush=True)
        return 1
    if d.get("status") == "error":
        print("replay error:", d.get("error"), flush=True)
        return 1

    post_compare(steps)
    seen = False
    last = ""
    while True:
        time.sleep(8)
        d = get()
        st = d.get("status")
        msg = (d.get("message") or "")[:100]
        line = f"{datetime.now():%H:%M:%S} {st} {msg}"
        if line != last:
            print(line, flush=True)
            last = line
        if st == "running":
            seen = True
        if seen and st in ("done", "error"):
            break

    if st == "error":
        print("ERROR", d.get("error"), flush=True)
        return 1

    rep = d.get("report") or {}
    print("SUMMARY", json.dumps(rep.get("summary"), ensure_ascii=False), flush=True)
    for t in rep.get("trades") or []:
        note = (t.get("note") or "")[:80]
        if "validation_error" in note:
            note = "validation_error"
        print(
            "ROW",
            t.get("decision"),
            t.get("order_type") or "-",
            t.get("outcome"),
            t.get("pnl_r"),
            note,
            flush=True,
        )
    out = rep.get("layer") == "compare"
    Path = __import__("pathlib").Path
    root = Path(__file__).resolve().parents[1]
    (root / "backtests" / "report-compare-rerun.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("DONE", flush=True)
    return 0 if out else 0


if __name__ == "__main__":
    raise SystemExit(main())