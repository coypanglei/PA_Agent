"""Full calendar-day walk: every 15m close on `day`, with token usage totals for billing."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.desk import _exec_note_suffix, _fetch_exec_bars, _pack, _settings_symbol_tf  # noqa: E402
from pa_agent.backtest.mt5_history import fetch_mt5_bars  # noqa: E402
from pa_agent.backtest.sample import day_bar_indices  # noqa: E402
from pa_agent.backtest.walk import walk_indices  # noqa: E402
from pa_agent.config.paths import PROJECT_ROOT, SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default="2026-10-14", help="Local calendar day YYYY-MM-DD")
    parser.add_argument("--model", default="workbuddy/deepseek-v4.1-flash")
    parser.add_argument(
        "--credits-baseline",
        type=float,
        default=None,
        help="Your WorkBuddy credits before this run (for delta in report)",
    )
    parser.add_argument("--out", default="")
    parser.add_argument("--dry-run", action="store_true", help="Only count bars, no LLM")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    settings = load_settings(SETTINGS_JSON_PATH)
    settings = settings.model_copy(deep=True)
    settings.provider = settings.provider.model_copy(update={"model": args.model})
    warmup = int(settings.general.analysis_bar_count or 100)

    symbol, timeframe, terminal = _settings_symbol_tf()
    day_dt = datetime.strptime(args.date, "%Y-%m-%d")
    start = day_dt - timedelta(days=7)
    end = day_dt + timedelta(days=2)
    bars, note = fetch_mt5_bars(symbol, timeframe, start, end, terminal_path=terminal)
    exec_bars, exec_note = _fetch_exec_bars(symbol, timeframe, start, end, terminal)
    if exec_bars:
        note = f"{note}；{_exec_note_suffix(exec_note)}"
    indices = day_bar_indices(bars, day=args.date, warmup=warmup)
    if not indices:
        print(f"no bars for {args.date} (warmup={warmup}, fetched={len(bars)})", file=sys.stderr)
        return 1

    print(
        f"model={settings.provider.model} day={args.date} steps={len(indices)} "
        f"est_llm_calls~{len(indices)} (each stage1+2)",
        flush=True,
    )
    if args.dry_run:
        print("dry-run OK", len(indices), "indices")
        return 0

    usage: dict = {}
    started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def _progress(done: int, total: int, when: str) -> None:
        print(f"{done}/{total} {when}", flush=True)

    rows = walk_indices(
        bars,
        indices,
        symbol=symbol,
        timeframe=timeframe,
        settings=settings,
        on_progress=_progress,
        usage_out=usage,
        exec_bars_asc=exec_bars or None,
    )

    out_name = args.out or f"report-day-{args.date.replace('-', '')}.json"
    title = f"单日 · {args.date} · {args.model}"
    report = _pack("day", title, len(indices), rows, bars, timeframe, note, exec_bars_asc=exec_bars or None)
    report["layer"] = "day"
    report["day"] = args.date
    report["model"] = args.model
    report["steps"] = len(indices)
    report["exec_timeframe"] = "5m" if exec_bars else ""
    report["usage"] = usage
    report["billing"] = {
        "credits_baseline": args.credits_baseline,
        "started_at": started,
        "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": "积分差额请在 WorkBuddy 后台用 credits_baseline 对比跑完后的余额",
    }

    out_path = PROJECT_ROOT / "backtests" / out_name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("USAGE", json.dumps(usage, ensure_ascii=False), flush=True)
    print("SUMMARY", json.dumps(report["summary"], ensure_ascii=False), flush=True)
    print("wrote", out_path, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())