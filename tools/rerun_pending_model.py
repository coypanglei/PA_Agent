"""Re-run two-stage analysis from saved pending snapshots (no MT5 inbox).

Example::

  python tools/rerun_pending_model.py --model codebuddy/deepseek-v4.1-flash \\
    --pending 2026-12-01_21-12-26_XAUUSD_15m \\
    --previous 2026-12-01_20-12-21_XAUUSD_15m
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.ai.client_factory import create_ai_client  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.config.paths import (  # noqa: E402
    EXPERIENCE_DIR,
    PROMPT_DIR,
    RECORDS_PENDING_DIR,
    SETTINGS_JSON_PATH,
)
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.demo.record_loader import frame_from_record_klines  # noqa: E402
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.analysis_history import load_record  # noqa: E402
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.util.threading import CancelToken  # noqa: E402

LOG_PATH = ROOT / "logs" / "rerun_model_compare.jsonl"


def _resolve_pending(name: str) -> Path:
    p = Path(name)
    if p.suffix != ".json":
        p = RECORDS_PENDING_DIR / f"{name}.json"
    if not p.is_file():
        p = RECORDS_PENDING_DIR / f"{name}_XAUUSD_15m.json"
    if not p.is_file():
        raise FileNotFoundError(name)
    return p


def _build_orch(settings) -> TwoStageOrchestrator:
    exp = ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=logging.getLogger("rerun"))
    client = create_ai_client(settings.provider, logging.getLogger("rerun"))
    asm = PromptAssembler(
        PROMPT_DIR,
        exp,
        prompt_settings=settings.prompt,
        risk_settings=settings.risk,
    )
    pending = PendingWriter(RECORDS_PENDING_DIR, logger=logging.getLogger("rerun"))
    return TwoStageOrchestrator(
        client=client,
        assembler=asm,
        router=route_strategy_files,
        validator=JsonValidator(settings),
        pending_writer=pending,
        exp_reader=exp,
        settings=settings,
    )


def _old_decision(record) -> dict:
    d = record.stage2_decision or {}
    dec = d.get("decision") if isinstance(d, dict) else None
    if not isinstance(dec, dict):
        return {}
    return {
        "order_type": dec.get("order_type"),
        "order_direction": dec.get("order_direction"),
        "entry_price": dec.get("entry_price"),
        "stop_loss_price": dec.get("stop_loss_price"),
        "trade_confidence": dec.get("trade_confidence"),
    }


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(description="Rerun pending snapshot with another model")
    p.add_argument("--model", required=True, help="provider.model override")
    p.add_argument("--pending", required=True, action="append", help="pending basename or path")
    p.add_argument("--previous", default="", help="previous pending for incremental delta")
    p.add_argument("--out", default=str(LOG_PATH))
    args = p.parse_args()

    settings = load_settings(SETTINGS_JSON_PATH).model_copy(deep=True)
    settings.provider = settings.provider.model_copy(update={"model": args.model.strip()})
    settings.mt5_execution = settings.mt5_execution.model_copy(
        update={"enabled": False, "dry_run": True}
    )

    prev_rec = None
    if args.previous.strip():
        prev_rec = load_record(_resolve_pending(args.previous.strip()))

    orch = _build_orch(settings)
    cancel = CancelToken()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    for name in args.pending:
        path = _resolve_pending(name)
        snap = load_record(path)
        if snap is None:
            print(f"skip unreadable: {path}", file=sys.stderr)
            continue

        sym = snap.meta.symbol
        tf = snap.meta.timeframe
        frame = frame_from_record_klines(
            snap.kline_data,
            symbol=sym,
            timeframe=tf,
            snapshot_ts_local_ms=snap.meta.timestamp_local_ms,
        )

        inc = 1 if prev_rec is not None else None
        print(f"=== {path.name} model={settings.provider.model} incremental={inc is not None} ===", flush=True)

        record = orch.submit(
            frame,
            cancel,
            lambda _ev: None,
            previous_record=prev_rec if inc else None,
            incremental_new_bar_count=inc,
        )

        new_dec = {}
        if record.stage2_decision and isinstance(record.stage2_decision, dict):
            new_dec = record.stage2_decision.get("decision") or {}

        row = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "pending": path.name,
            "model": settings.provider.model,
            "old_ai_model": (snap.meta.ai_provider or {}).get("model"),
            "old_decision": _old_decision(snap),
            "new_decision": {
                "order_type": new_dec.get("order_type"),
                "order_direction": new_dec.get("order_direction"),
                "entry_price": new_dec.get("entry_price"),
                "stop_loss_price": new_dec.get("stop_loss_price"),
                "trade_confidence": new_dec.get("trade_confidence"),
            },
            "usage": record.usage_total,
            "exception": str(record.exception) if record.exception else None,
        }
        with out_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

        print(
            f"OLD: {row['old_decision']}",
            flush=True,
        )
        print(
            f"NEW: {row['new_decision']} tokens={row['usage'].get('total_tokens') if row['usage'] else '?'}",
            flush=True,
        )
        if row["exception"]:
            print(f"ERR: {row['exception']}", flush=True)

    print(f"Log: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())