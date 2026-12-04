"""Replay closed 15m bars: measure tokens (delta vs continuation) without MT5 inbox.

Examples::

  # Token estimate only (no API):
  python tools/pa_replay.py --steps 5 --mode delta --prompt-only

  # Live API, no inbox (forced enabled=false):
  python tools/pa_replay.py --steps 3 --mode delta --call-api

  # Full two-stage replay:
  python tools/pa_replay.py --steps 2 --mode continuation --call-api
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.ai.client_factory import create_ai_client  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.ai.token_counter import estimate_tokens  # noqa: E402
from pa_agent.config.paths import (  # noqa: E402
    EXPERIENCE_DIR,
    PROMPT_DIR,
    RECORDS_PENDING_DIR,
    REPLAY_TOKEN_LOG_PATH,
    SETTINGS_JSON_PATH,
)
from pa_agent.config.settings import Settings, load_settings  # noqa: E402
from pa_agent.data.base import KlineBar, normalize_kline_bar  # noqa: E402
from pa_agent.data.mt5 import MT5Source, _TF_MAP  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.util.event_bus import EventBus  # noqa: E402
from pa_agent.util.threading import CancelToken, OrchestratorEvent  # noqa: E402

logger = logging.getLogger("pa_replay")


def _fetch_closed_history(
    symbol: str,
    timeframe: str,
    total: int,
    *,
    terminal_path: str,
) -> list[KlineBar]:
    """Newest-first closed bars for replay (forming bar excluded)."""
    import MetaTrader5 as mt5  # type: ignore[import]

    src = MT5Source(terminal_path=terminal_path or "")
    src.connect()
    try:
        src.subscribe(symbol, timeframe)
        tf_name = _TF_MAP[timeframe]
        tf_const = getattr(mt5, tf_name)
        mt5.symbol_select(symbol, True)

        def _pull():
            return mt5.copy_rates_from_pos(symbol, tf_const, 0, total + 2)

        rates = src._link.run(_pull, lock_timeout_s=30.0, retries=1)
        if rates is None or len(rates) < 3:
            raise RuntimeError(f"MT5 rates insufficient: {mt5.last_error()}")
        # oldest-first; drop newest (often forming)
        closed = rates[:-1]
        bars: list[KlineBar] = []
        for i, rate in enumerate(reversed(closed)):
            ts_ms = int(rate["time"]) * 1000
            try:
                vol = float(rate["tick_volume"])
            except (KeyError, TypeError, ValueError):
                try:
                    vol = float(rate["real_volume"])
                except (KeyError, TypeError, ValueError):
                    vol = 0.0
            bars.append(
                normalize_kline_bar(
                    KlineBar(
                        seq=i + 1,
                        ts_open=ts_ms,
                        open=float(rate["open"]),
                        high=float(rate["high"]),
                        low=float(rate["low"]),
                        close=float(rate["close"]),
                        volume=vol,
                        closed=True,
                    )
                )
            )
        return bars
    finally:
        src.disconnect()


def _apply_replay_settings(settings: Settings, args: argparse.Namespace) -> Settings:
    prompt = settings.prompt.model_copy(update={"stage1_mode": args.mode})
    mt5 = settings.mt5_execution.model_copy(
        update={"enabled": False, "dry_run": True}
    )
    return settings.model_copy(update={"prompt": prompt, "mt5_execution": mt5})


def _build_orchestrator(settings: Settings) -> TwoStageOrchestrator:
    exp = ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=logger)
    client = create_ai_client(settings.provider, logger_=logger)
    asm = PromptAssembler(
        PROMPT_DIR,
        exp,
        prompt_settings=settings.prompt,
        risk_settings=getattr(settings, "risk", None),
    )
    bus = EventBus()
    pending = PendingWriter(
        pending_dir=RECORDS_PENDING_DIR,
        event_bus=bus,
        api_key=settings.provider.api_key,
    )
    return TwoStageOrchestrator(
        client=client,
        assembler=asm,
        router=route_strategy_files,
        validator=JsonValidator(settings),
        pending_writer=pending,
        exp_reader=exp,
        settings=settings,
    )


def _append_replay_log(row: dict) -> None:
    REPLAY_TOKEN_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REPLAY_TOKEN_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _estimate_stage1(assembler: PromptAssembler, messages: list[dict], model: str) -> int:
    return estimate_tokens(messages, model_hint="cl100k_base")


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PA bar replay for token comparison")
    parser.add_argument("--symbol", default="")
    parser.add_argument("--timeframe", default="15m")
    parser.add_argument("--steps", type=int, default=5, help="Incremental steps after warmup")
    parser.add_argument("--warmup", type=int, default=1, help="First full-analysis step index")
    parser.add_argument(
        "--mode",
 choices=["delta", "continuation", "full"],
        default="delta",
    )
    parser.add_argument("--prompt-only", action="store_true", help="Estimate tokens; no API calls")
    parser.add_argument("--call-api", action="store_true", help="Run real LLM (default if neither flag)")
    parser.add_argument("--history-bars", type=int, default=0, help="0 = bar_count+steps+warmup+20")
    args = parser.parse_args(argv)

    if not args.prompt_only and not args.call_api:
        args.call_api = True

    settings = _apply_replay_settings(load_settings(SETTINGS_JSON_PATH), args)
    sym = (args.symbol or settings.mt5_execution.symbol or settings.general.last_symbol or "XAUUSD").strip()
    tf = (args.timeframe or settings.general.last_timeframe or "15m").strip()
    n = int(settings.general.analysis_bar_count or 100)
    need = args.history_bars or (n + args.steps + args.warmup + 25)

    bars = _fetch_closed_history(
        sym,
        tf,
        need,
        terminal_path=settings.mt5_execution.terminal_path or "",
    )
    if len(bars) < n + args.warmup + 1:
        print(f"Not enough history: have {len(bars)}, need {n + args.warmup + 1}", file=sys.stderr)
        return 1

    assembler = PromptAssembler(
        PROMPT_DIR,
        ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=logger),
        prompt_settings=settings.prompt,
        risk_settings=settings.risk,
    )

    start_idx = n - 1 + args.warmup
    end_idx = min(len(bars) - 1, start_idx + args.steps)
    previous = None
    cancel = CancelToken()
    orch = None if args.prompt_only else _build_orchestrator(settings)

    for step_i, idx in enumerate(range(start_idx, end_idx + 1)):
        slice_bars = bars[: idx + 1]
        frame = build_analysis_frame(slice_bars, n, sym, tf)
        if frame is None:
            continue
        inc = None if previous is None else 1

        if args.prompt_only:
            if previous is None or inc is None:
                msgs = assembler.build_stage1(frame)
            elif args.mode == "delta":
                msgs = assembler.build_stage1_delta(frame, previous, inc)
            else:
                msgs = assembler.build_incremental_stage1(
                    frame, previous, inc, provider_settings=settings.provider
                )
            est = _estimate_stage1(assembler, msgs, settings.provider.model)
            row = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "mode": args.mode,
                "step": step_i,
                "k1_ts_open_ms": int(frame.bars[0].ts_open),
                "messages": len(msgs),
                "est_prompt_tokens": est,
                "prompt_only": True,
            }
            _append_replay_log(row)
            print(
                f"step {step_i} mode={args.mode} msgs={len(msgs)} est_prompt≈{est} "
                f"K1={frame.bars[0].ts_open}",
                flush=True,
            )
            previous = previous or _dummy_record(frame, settings)
            if previous is not None and inc:
                previous = _bump_dummy_record(previous, frame)
            continue

        assert orch is not None
        record = orch.submit(
            frame,
            cancel,
            lambda ev: None,
            previous_record=previous,
            incremental_new_bar_count=inc,
        )

        usage = record.usage_total or {}
        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "mode": args.mode,
            "step": step_i,
            "k1_ts_open_ms": int(frame.bars[0].ts_open),
            "usage_total": usage,
            "record_id": getattr(record.meta, "timestamp_local_ms", None),
            "prompt_only": False,
        }
        _append_replay_log(row)
        print(
            f"step {step_i} total_tokens={usage.get('total_tokens')} "
            f"prompt={usage.get('prompt_tokens')} completion={usage.get('completion_tokens')}",
            flush=True,
        )
        previous = record

    print(f"Log: {REPLAY_TOKEN_LOG_PATH}", flush=True)
    return 0


def _dummy_record(frame, settings):
    from pa_agent.records.schema import AnalysisRecord, RecordMeta

    return AnalysisRecord(
        meta=RecordMeta(
            timestamp_local_iso="",
            timestamp_local_ms=0,
            symbol=frame.symbol,
            timeframe=frame.timeframe,
            bar_count=len(frame.bars),
            ai_provider={},
        ),
        kline_data=[asdict(b) for b in frame.bars],
        htf_text="",
        stage1_messages=[],
        stage1_response=None,
        stage1_diagnosis={"cycle_position": "trading_range", "direction": "neutral", "gate_result": "proceed"},
        stage2_messages=[],
        stage2_response=None,
        stage2_decision=None,
        strategy_files_used=[],
        experience_loaded=[],
        exception=None,
        usage_total={},
    )


def _bump_dummy_record(prev, frame):
    from copy import deepcopy

    rec = deepcopy(prev)
    rec.kline_data = [asdict(b) for b in frame.bars]
    rec.meta = rec.meta.model_copy(update={"bar_count": len(frame.bars)})
    return rec


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run())