"""Live vs backtest reconciliation: the same bars must produce the same signals.

Signal ids are deterministic (setup, side, bar time, zone), so the sets of
placed ids from logs/engine/events.jsonl and from a fresh backtest over the
same window must match. Fills/exits may differ by slippage; signals may not.

    python tools/eng_reconcile.py --since 2026-12-04
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.runner import run_backtest  # noqa: E402
from pa_engine.config import load_params  # noqa: E402
from pa_engine.data.store import load_frame  # noqa: E402
from pa_engine.live.runner import EVENTS  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v001")
    ap.add_argument("--since", required=True, help="YYYY-MM-DD (UTC)")
    args = ap.parse_args()
    start = int(pd.Timestamp(args.since, tz="UTC").timestamp() * 1000)
    live_placed: dict[str, dict] = {}
    live_bars: list[int] = []
    if EVENTS.exists():
        for line in EVENTS.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("params") != args.params:
                continue
            if e.get("kind") == "bar" and e.get("bar_ts", 0) >= start:
                live_bars.append(int(e["bar_ts"]))
            if e.get("src") == "engine" and e.get("kind") in ("placed", "blocked") and e.get("ts", 0) >= start:
                live_placed[e["id"]] = e
    if not live_bars:
        print("no live bars since", args.since)
        return 1
    p = load_params(args.params)
    bars = load_frame(p.symbol, p.timeframe)
    end = max(live_bars) + bars.tf_ms
    first = min(live_bars)
    from pa_engine.llm.veto import build_filters

    filters = build_filters(p.model_copy(update={"llm": p.llm.model_copy(update={"veto": "cached" if p.llm.veto != "off" else "off"})}))
    res = run_backtest(p, bars, start_ms=first, end_ms=end, keep_events=True, filters=filters)
    bt = {e["id"]: e for e in res.events if e["kind"] in ("placed", "blocked")}
    only_live = sorted(set(live_placed) - set(bt))
    only_bt = sorted(set(bt) - set(live_placed))
    report = {
        "window": [first, end],
        "live_bars": len(live_bars),
        "live_signals": len(live_placed),
        "backtest_signals": len(bt),
        "matched": len(set(live_placed) & set(bt)),
        "only_live": [live_placed[k] for k in only_live],
        "only_backtest": [bt[k] for k in only_bt],
        "ok": not only_live and not only_bt,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("RECONCILE", "OK" if report["ok"] else "MISMATCH")
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
