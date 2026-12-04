"""One-shot compare walk with optional model override (does not write settings.json)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.desk import _pack, run_replay  # noqa: E402
from pa_agent.backtest.sample import compare_bar_indices  # noqa: E402
from pa_agent.backtest.walk import walk_indices  # noqa: E402
from pa_agent.config.paths import PROJECT_ROOT, SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--out", default="report-compare-v41flash.json")
    args = parser.parse_args()

    settings = load_settings(SETTINGS_JSON_PATH)
    settings = settings.model_copy(deep=True)
    settings.provider = settings.provider.model_copy(deep=True, update={"model": args.model})

    print(f"model={settings.provider.model}", flush=True)
    replay = run_replay()
    from pa_agent.backtest.desk import _lock, _state

    with _lock:
        bars = list(_state["bars"])
        exec_bars = list(_state.get("exec_bars") or [])
        plans = list(_state["plans"])
        symbol = _state["symbol"]
        timeframe = _state["timeframe"]
        note = _state["clock_note"]

    warmup = int(settings.general.analysis_bar_count or 100)
    steps = max(1, min(12, args.steps))
    indices = compare_bar_indices(plans, bars, timeframe, steps=steps, warmup=warmup)
    if not indices:
        print("no compare indices", file=sys.stderr)
        return 1

    def _progress(done: int, total: int, when: str) -> None:
        print(f"{done}/{total} {when}", flush=True)

    rows = walk_indices(
        bars,
        indices,
        symbol=symbol,
        timeframe=timeframe,
        settings=settings,
        on_progress=_progress,
        exec_bars_asc=exec_bars or None,
    )
    title = f"第二层 · 对照 · {args.model}"
    report = _pack("compare", title, len(indices), rows, bars, timeframe, note, exec_bars_asc=exec_bars or None)
    report["steps"] = len(indices)
    report["model"] = args.model
    out_path = PROJECT_ROOT / "backtests" / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps(report["summary"], ensure_ascii=False), flush=True)
    for t in rows:
        note = (t.get("note") or "")[:70]
        if "validation_error" in (t.get("note") or ""):
            note = "validation_error"
        print(
            t.get("decision"),
            t.get("order_type") or "-",
            t.get("outcome"),
            t.get("pnl_r"),
            note,
            flush=True,
        )
    print("wrote", out_path, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())