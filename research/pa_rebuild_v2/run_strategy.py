"""Standalone offline PA research CLI. Never loads application settings."""
from __future__ import annotations
import argparse
from dataclasses import asdict, replace
import hashlib
import json
from math import isfinite
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pandas as pd
from pa_engine.price_action import PAConfig, run

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Parquet with ts UTC milliseconds and bid OHLC")
    parser.add_argument("output", type=Path, help="New output directory")
    parser.add_argument("--mode", choices=("prototype", "video-entry", "reconstructed", "reconstructed-fixed", "qualified"), default="video-entry")
    parser.add_argument("--tick-size", type=float, required=True)
    parser.add_argument("--point", type=float, required=True, help="Price per spread point")
    parser.add_argument("--spread-floor", type=float, required=True, help="Assumed minimum spread in price units")
    parser.add_argument("--slippage", type=float, required=True, help="Adverse price slippage per fill")
    parser.add_argument("--bar-minutes", type=float, help="Known bar duration for explicit decision availability")
    parser.add_argument("--equity", type=float, default=10000)
    parser.add_argument("--risk-fraction", type=float, default=.01)
    parser.add_argument("--close-at-end", action="store_true")
    args = parser.parse_args()
    if not all(isfinite(value) for value in (args.point, args.tick_size, args.spread_floor, args.slippage, args.equity, args.risk_fraction)):
        parser.error("numeric arguments must be finite")
    if args.point <= 0 or args.tick_size <= 0 or args.spread_floor < 0 or args.slippage < 0:
        parser.error("tick and point must be positive, costs nonnegative")
    if args.bar_minutes is not None and (not isfinite(args.bar_minutes) or args.bar_minutes <= 0):
        parser.error("bar-minutes must be finite and positive")
    if args.output.exists():
        parser.error("output directory already exists, choose a new directory")
    data = pd.read_parquet(args.data)
    if "ts" not in data or data.ts.duplicated().any() or not data.ts.is_monotonic_increasing:
        parser.error("ts must be unique, non-null, strictly increasing UTC milliseconds")
    frame = data[["open", "high", "low", "close"]].copy()
    frame.index = pd.to_datetime(data.ts, unit="ms", utc=True)
    raw_spread = data["spread"] if "spread" in data else pd.Series(float("nan"), index=data.index)
    frame["spread"] = (raw_spread.fillna(0) * args.point).clip(lower=args.spread_floor).to_numpy()
    cfg = PAConfig()
    cfg = replace(cfg, execution=replace(cfg.execution, initial_equity=args.equity, risk_fraction=args.risk_fraction, slippage=args.slippage))
    module = ROOT / "pa_engine" / "price_action"
    names = ["__init__.py", "config.py", "types.py", "features.py", "strategy.py", "execution.py"]
    if args.mode.startswith("reconstructed") or args.mode=="qualified":
        from pa_engine.price_action.reconstructed import ReconstructedConfig, run_reconstructed
        from pa_engine.price_action.video_entries import VideoEntryConfig
        entry=VideoEntryConfig(tick_size=args.tick_size, bar_duration=None if args.bar_minutes is None else pd.Timedelta(minutes=args.bar_minutes))
        integrated=ReconstructedConfig(pa_config=cfg, entry_config=entry, managed=args.mode in ("reconstructed","qualified"), close_at_end=args.close_at_end)
        if args.mode=="qualified":
            from pa_engine.price_action.qualified import run_qualified
            result=run_qualified(frame, integrated)
            names.extend(["qualified.py","opportunity.py"])
        else:
            result=run_reconstructed(frame, integrated)
        names.extend(["video_entries.py", "structural.py", "context.py", "managed_execution.py", "reconstructed.py"])
    elif args.mode == "video-entry":
        from pa_engine.price_action.video_entries import VideoEntryConfig, run_video_entries
        result = run_video_entries(frame, cfg, video_config=VideoEntryConfig(tick_size=args.tick_size, bar_duration=None if args.bar_minutes is None else pd.Timedelta(minutes=args.bar_minutes)), close_at_end=args.close_at_end)
        names.append("video_entries.py")
    else:
        result = run(frame, cfg, close_at_end=args.close_at_end)
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ("trades", "signals", "states", "journal"):
        table = getattr(result, name).copy()
        for column in table.columns:
            if table[column].map(lambda value: isinstance(value, (dict, tuple, list))).any():
                table[column] = table[column].map(lambda value: json.dumps(value, ensure_ascii=False, default=str) if isinstance(value, (dict, tuple, list)) else value)
        table.to_csv(args.output / (name + ".csv"), index=False, encoding="utf-8-sig")
    manifest = {"mode": args.mode, "parameters": asdict(cfg), "arguments": vars(args), "source_sha256": {name: hashlib.sha256((module/name).read_bytes()).hexdigest() for name in names}, "data_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(), "rows": len(frame), "missing_spread": int(raw_spread.isna().sum()), "zero_spread": int((raw_spread == 0).sum()), "summary": result.summary, "warning": "Offline research only. Costs are assumptions. Bar timestamps are labels, not exact decision/fill times. No live connection or secret settings are used."}
    (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "closed_trades": len(result.trades), "summary": result.summary}, default=str, ensure_ascii=False))

if __name__ == "__main__":
    main()
