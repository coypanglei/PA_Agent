"""Replay trade_records signals against historical K-lines (fill simulation).

This is **not** a full walk-forward LLM backtest (that would call TwoStageOrchestrator
on every bar). It validates past PA decisions with conservative OHLC rules:

- 限价单 / 突破单 / 市价单 entry + stop/target on forward closed bars
- Same-bar stop before target when both touched (conservative)

Examples::

    cd PA_Agent
    python tools/run_backtest.py --csv trade_records/159607_1d.csv
    python tools/run_backtest.py --csv trade_records/159607_1d.csv --source eastmoney --bars 400
    python tools/run_backtest.py --csv ..\\CSkhQuant-main\\...\\pa_signals_159607.csv ^
        --duckdata D:/duckdata --code 159607.SZ --timeframe 5m --long-only
    python tools/run_backtest.py --mode walk-llm --symbol 159607 --timeframe 1d --max-steps 2
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.history import (  # noqa: E402
    bars_oldest_first,
    decision_ms_local,
    forward_closed_bars,
    index_at_or_before,
)
from pa_agent.backtest.simulator import SimulatedTrade, TradeOutcome, simulate_trade_on_bars  # noqa: E402
from pa_agent.backtest.trade_records import load_trade_signals_from_csv  # noqa: E402
from pa_agent.config.paths import SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.data.base import KlineBar  # noqa: E402
from pa_agent.data.factory import create_data_source  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402

KH_ROOT = ROOT.parent.parent / "CSkhQuant-main" / "CSkhQuant-main"


def _is_long_direction(text: str) -> bool:
    t = (text or "").strip()
    if "多" in t or t.lower() in ("long", "buy", "bull"):
        return True
    if "空" in t or t.lower() in ("short", "sell", "bear"):
        return False
    return True


def _resample_ohlc(df, rule: str):
    import pandas as pd

    x = df.set_index("time")
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    if "amount" in x.columns:
        agg["amount"] = "sum"
    r = x.resample(rule, label="right", closed="right").agg(agg)
    return r.dropna(subset=["open", "high", "low", "close"]).reset_index()


def _df_to_bars_asc(df) -> list[KlineBar]:
    import pandas as pd

    bars: list[KlineBar] = []
    for _, row in df.iterrows():
        ts = pd.Timestamp(row["time"])
        bars.append(
            KlineBar(
                seq=0,
                ts_open=int(ts.timestamp() * 1000),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row.get("volume", 0) or 0),
                amount=float(row.get("amount", 0) or 0),
                closed=True,
            )
        )
    return bars


def _load_bars_duckdb(
    duckdata: str,
    code: str,
    *,
    timeframe: str,
    start: str,
    end: str,
) -> list[KlineBar]:
    if KH_ROOT.is_dir() and str(KH_ROOT) not in sys.path:
        sys.path.insert(0, str(KH_ROOT))
    from duckdb_storage.stock_db import StockDB  # noqa: E402

    import pandas as pd

    db = StockDB(code, duckdata, read_only=True)
    try:
        df = db.get_kline("5m", start_time=start, end_time=end)
    finally:
        db.close()
    if df.empty:
        return []
    df = df.copy()
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time")
    tf = (timeframe or "5m").lower()
    if tf in ("15m", "15min"):
        df = _resample_ohlc(df, "15min")
    elif tf not in ("5m", "5min"):
        raise ValueError(f"duckdb replay supports 5m/15m execution, got {timeframe!r}")
    return _df_to_bars_asc(df)


def _fetch_bars(ds, symbol: str, timeframe: str, need: int, *, attempts: int = 3):
    last_exc: Exception | None = None
    for i in range(attempts):
        try:
            ds.connect()
            ds.subscribe(symbol, timeframe)
            return ds.latest_snapshot(need)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if i + 1 < attempts:
                time.sleep(3)
        finally:
            try:
                ds.disconnect()
            except Exception:  # noqa: BLE001
                pass
    raise last_exc  # type: ignore[misc]


def _print_trade_row(signal, sim: SimulatedTrade) -> None:
    pnl = sim.pnl_r
    pnl_s = f"{pnl:+.2f}R" if pnl is not None else "—"
    print(
        f"{signal.record_time:%Y-%m-%d %H:%M}  "
        f"{signal.order_direction} {signal.order_type}  "
        f"entry={signal.entry_price} sl={signal.stop_loss_price} tp={signal.take_profit_price}  "
        f"→ {sim.outcome.value}  {pnl_s}  ({sim.note or 'ok'})"
    )


def run_replay_csv(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    if not csv_path.is_file():
        print(f"CSV not found: {csv_path}", file=sys.stderr)
        return 2

    signals = load_trade_signals_from_csv(csv_path)
    if not signals:
        print("No tradable rows in CSV (all 不下单 or missing prices).")
        return 0

    if args.long_only:
        before = len(signals)
        signals = [s for s in signals if _is_long_direction(s.order_direction)]
        print(f"Long-only: {len(signals)}/{before} signals kept")
        if not signals:
            return 0

    symbol = args.symbol or signals[0].symbol
    timeframe = args.timeframe or signals[0].timeframe or "15m"
    settings = load_settings(SETTINGS_JSON_PATH)
    source = args.source or settings.general.last_data_source or "eastmoney"

    exec_tf = (args.exec_timeframe or timeframe).lower()
    if args.duckdata:
        duck_start = args.duck_start or "20241101"
        duck_end = args.duck_end or "20260429"
        code = args.code or f"{symbol}.SZ"
        print(f"Data: duckdb {code} exec={exec_tf}  {duck_start}..{duck_end}")
        asc = _load_bars_duckdb(
            args.duckdata, code, timeframe=exec_tf, start=duck_start, end=duck_end
        )
    else:
        print(f"Data: {source}  {symbol} {exec_tf}  bars={args.bars}")
        ds = create_data_source(source)
        raw = _fetch_bars(ds, symbol, exec_tf, args.bars)
        asc = bars_oldest_first(raw)
    if len(asc) < 20:
        print("Too few closed bars from data source.", file=sys.stderr)
        return 1

    results: list[tuple[object, SimulatedTrade]] = []
    for sig in signals:
        if sig.symbol and sig.symbol != symbol:
            continue
        if sig.timeframe and sig.timeframe != timeframe:
            continue
        ts_ms = decision_ms_local(sig.record_time)
        idx = index_at_or_before(asc, ts_ms)
        if idx is None:
            sim = SimulatedTrade(
                outcome=TradeOutcome.NO_TRADE,
                order_type=sig.order_type,
                direction=sig.order_direction,
                entry=sig.entry_price,
                stop=sig.stop_loss_price,
                take_profit=sig.take_profit_price,
                fill_bar_ts=None,
                exit_bar_ts=None,
                exit_price=None,
                pnl_r=None,
                bars_waited_entry=0,
                bars_in_trade=0,
                note="decision time before history window",
            )
        else:
            fwd = forward_closed_bars(asc, after_index=idx)
            if not fwd:
                sim = SimulatedTrade(
                    outcome=TradeOutcome.EXPIRED,
                    order_type=sig.order_type,
                    direction=sig.order_direction,
                    entry=sig.entry_price,
                    stop=sig.stop_loss_price,
                    take_profit=sig.take_profit_price,
                    fill_bar_ts=None,
                    exit_bar_ts=int(asc[idx].ts_open),
                    exit_price=float(asc[idx].close),
                    pnl_r=0.0,
                    bars_waited_entry=0,
                    bars_in_trade=0,
                    note="pending at history end (no later bars)",
                )
                results.append((sig, sim))
                _print_trade_row(sig, sim)
                continue
            sim = simulate_trade_on_bars(
                order_type=sig.order_type,
                direction=sig.order_direction,
                entry=sig.entry_price or 0.0,
                stop=sig.stop_loss_price or 0.0,
                take_profit=sig.take_profit_price or 0.0,
                forward_bars=fwd,
                max_bars_to_fill=args.max_fill_bars,
            )
        results.append((sig, sim))
        _print_trade_row(sig, sim)

    closed = [s for _, s in results if s.pnl_r is not None and s.outcome in (TradeOutcome.STOP, TradeOutcome.TARGET, TradeOutcome.OPEN)]
    if closed:
        total_r = sum(float(s.pnl_r or 0) for s in closed)
        wins = sum(1 for s in closed if (s.pnl_r or 0) > 0)
        print(f"\nSummary: {len(closed)} resolved/floating trades, win={wins}/{len(closed)}, sum(R)={total_r:+.2f}")

    if args.json_out:
        payload = [
            {
                "signal": {
                    "record_time": sig.record_time.isoformat(sep=" "),
                    "symbol": sig.symbol,
                    "timeframe": sig.timeframe,
                    "order_type": sig.order_type,
                    "order_direction": sig.order_direction,
                    "entry_price": sig.entry_price,
                    "stop_loss_price": sig.stop_loss_price,
                    "take_profit_price": sig.take_profit_price,
                },
                "simulation": {k: (v.value if hasattr(v, "value") else v) for k, v in asdict(sim).items()},
            }
            for sig, sim in results
        ]
        Path(args.json_out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote {args.json_out}")

    return 0


def run_walk_llm(args: argparse.Namespace) -> int:
    """Walk-forward: run TwoStageOrchestrator on rolling windows (LLM cost)."""
    import logging
    import tempfile

    from pa_agent.ai.deepseek_client import DeepSeekClient
    from pa_agent.ai.json_validator import JsonValidator
    from pa_agent.ai.prompt_assembler import PromptAssembler
    from pa_agent.ai.router import route_strategy_files
    from pa_agent.config.paths import EXPERIENCE_DIR, PROMPT_DIR
    from pa_agent.orchestrator.two_stage import TwoStageOrchestrator
    from pa_agent.records.experience_reader import ExperienceReader
    from pa_agent.records.pending_writer import PendingWriter
    from pa_agent.util.event_bus import EventBus
    from pa_agent.util.threading import CancelToken

    logging.basicConfig(level=logging.WARNING)

    settings = load_settings(SETTINGS_JSON_PATH)
    symbol = args.symbol or settings.general.last_symbol
    timeframe = args.timeframe or settings.general.last_timeframe
    bar_count = args.analysis_bars or settings.general.analysis_bar_count
    source = args.source or settings.general.last_data_source

    ds = create_data_source(source)
    raw = _fetch_bars(ds, symbol, timeframe, args.bars)
    asc = bars_oldest_first(raw)
    if len(asc) < bar_count + args.max_steps + 5:
        print("Not enough history for walk-forward.", file=sys.stderr)
        return 1

    asm = PromptAssembler(PROMPT_DIR)
    client = DeepSeekClient(settings)
    validator = JsonValidator()
    exp = ExperienceReader(EXPERIENCE_DIR)
    bus = EventBus()

    with tempfile.TemporaryDirectory() as tmp:
        pending = PendingWriter(Path(tmp))
        orch = TwoStageOrchestrator(
            prompt_assembler=asm,
            llm_client=client,
            json_validator=validator,
            experience_reader=exp,
            pending_writer=pending,
            event_bus=bus,
            settings=settings,
        )
        cancel = CancelToken()

        # Walk index: use frame ending at bar i (inclusive), simulate on bars after i
        start = bar_count
        end = min(len(asc) - 1, start + args.max_steps)
        prev_record = None

        for end_idx in range(start, end):
            window = asc[end_idx - bar_count + 1 : end_idx + 1]
            # Newest-first for build_analysis_frame
            window_nf = list(reversed(window))
            frame = build_analysis_frame(window_nf, bar_count, symbol, timeframe)
            if frame is None:
                print(f"step {end_idx - start}: frame build failed")
                continue

            files = route_strategy_files(frame)
            record = orch.submit(
                frame,
                strategy_files=files,
                cancel_token=cancel,
                previous_record=prev_record if args.chained else None,
            )
            prev_record = record if args.chained else None
            dec = (record.stage2_decision or {}).get("decision") or {}
            ot = dec.get("order_type", "?")
            print(f"step {end_idx - start} @ ts={window[-1].ts_open}: {ot}")

            if ot in ("限价单", "突破单", "市价单"):
                fwd = forward_closed_bars(asc, after_index=end_idx)
                sim = simulate_trade_on_bars(
                    order_type=str(ot),
                    direction=str(dec.get("order_direction") or ""),
                    entry=float(dec.get("entry_price") or 0),
                    stop=float(dec.get("stop_loss_price") or 0),
                    take_profit=float(dec.get("take_profit_price") or 0),
                    forward_bars=fwd,
                    max_bars_to_fill=args.max_fill_bars,
                )
                print(f"  sim → {sim.outcome.value}  pnl={sim.pnl_r}")

    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="PA Agent backtest / signal replay")
    p.add_argument("--mode", choices=("replay-csv", "walk-llm"), default="replay-csv")
    p.add_argument("--csv", type=str, default="", help="trade_records CSV path")
    p.add_argument("--symbol", type=str, default="")
    p.add_argument("--timeframe", type=str, default="")
    p.add_argument("--source", type=str, default="", help="data source kind (default: settings)")
    p.add_argument("--bars", type=int, default=400, help="historical bars to fetch")
    p.add_argument("--max-fill-bars", type=int, default=40)
    p.add_argument("--max-steps", type=int, default=5, help="walk-llm: orchestrator steps")
    p.add_argument("--analysis-bars", type=int, default=0)
    p.add_argument("--chained", action="store_true", help="walk-llm: pass previous_record")
    p.add_argument("--json-out", type=str, default="")
    p.add_argument("--long-only", action="store_true", help="replay-csv: skip short signals")
    p.add_argument("--exec-timeframe", type=str, default="", help="fill simulation bar size (5m/15m)")
    p.add_argument("--duckdata", type=str, default="", help="DuckDB root (KhQuant); uses 5m→15m resample")
    p.add_argument("--code", type=str, default="", help="duckdb symbol e.g. 159607.SZ")
    p.add_argument("--duck-start", type=str, default="", help="duckdb window start YYYYMMDD")
    p.add_argument("--duck-end", type=str, default="", help="duckdb window end YYYYMMDD")
    args = p.parse_args()

    if args.mode == "replay-csv":
        if not args.csv:
            default = ROOT / "trade_records" / "159607_1d.csv"
            args.csv = str(default)
        return run_replay_csv(args)
    return run_walk_llm(args)


if __name__ == "__main__":
    raise SystemExit(main())
