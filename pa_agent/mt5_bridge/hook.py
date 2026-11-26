"""Optional post-stage2 MT5 execution (when enabled in settings)."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pa_agent.config.paths import MT5_SIGNALS_INBOX_DIR
from pa_agent.mt5_bridge.decision import is_tradable_decision
from pa_agent.mt5_bridge.execution_audit import (
    log_cancel_pending,
    log_inbox_execution,
    register_inbox_written,
)
from pa_agent.mt5_bridge.executor import cancel_pa_pending_orders, execute_decision
from pa_agent.mt5_bridge.prompt_snapshot import normalize_pa_pending_action

logger = logging.getLogger(__name__)


def maybe_execute_stage2(settings: Any, stage2_decision: dict[str, Any] | None) -> None:
    """If ``mt5_execution`` enabled, send decision to MT5 (respects dry_run)."""
    if not stage2_decision:
        return
    cfg = getattr(settings, "mt5_execution", None)
    if cfg is None or not getattr(cfg, "enabled", False):
        return
    if not getattr(cfg, "auto_execute_after_stage2", False):
        return
    decision = stage2_decision.get("decision") if isinstance(stage2_decision, dict) else None
    if not isinstance(decision, dict) or not is_tradable_decision(decision):
        return
    record_id = str(decision.get("decision_id") or stage2_decision.get("record_id") or "")
    try:
        risk = getattr(settings, "risk", None)
        result = execute_decision(decision, settings=cfg, risk_settings=risk)
        log_inbox_execution(
            record_id or "stage2_direct",
            symbol=str(cfg.symbol),
            inbox_payload=stage2_decision if isinstance(stage2_decision, dict) else None,
            result=result,
            audit=result.audit,
            dry_run=bool(result.dry_run),
        )
        if not result.ok:
            logger.warning("MT5 bridge: %s", result.message)
        else:
            logger.info("MT5 bridge: %s", result.message)
    except Exception as exc:  # noqa: BLE001
        logger.exception("MT5 bridge failed: %s", exc)


def maybe_cancel_pending_on_no_order(settings: Any, stage2_decision: dict[str, Any] | None) -> None:
    """When Stage2 is 不下单, cancel PA pending only if model sets pa_pending_action=cancel."""
    if not stage2_decision:
        return
    cfg = getattr(settings, "mt5_execution", None)
    if cfg is None or not getattr(cfg, "enabled", False):
        return
    if not getattr(cfg, "cancel_pending_when_no_order", True):
        return
    decision = stage2_decision.get("decision") if isinstance(stage2_decision, dict) else None
    if not isinstance(decision, dict) or is_tradable_decision(decision):
        return
    ot = str(decision.get("order_type") or "").strip()
    if ot not in ("不下单", "no_order", "观望"):
        return
    record_id = str(decision.get("decision_id") or stage2_decision.get("record_id") or "")
    action = normalize_pa_pending_action(decision.get("pa_pending_action"))
    try:
        if action == "cancel":
            n = cancel_pa_pending_orders(cfg)
            log_cancel_pending(
                symbol=str(cfg.symbol),
                cancelled=n,
                dry_run=bool(cfg.dry_run),
                record_id=record_id or None,
                message=f"model pa_pending_action=cancel, cancelled {n} pending",
                reason_code="cancel_pending_model",
            )
            if n:
                logger.info(
                    "MT5 bridge: cancelled %s pending order(s) (pa_pending_action=cancel)",
                    n,
                )
            return
        log_cancel_pending(
            symbol=str(cfg.symbol),
            cancelled=0,
            dry_run=bool(cfg.dry_run),
            record_id=record_id or None,
            message=(
                "skip cancel: 不下单 with pa_pending_action=keep"
                if action == "keep"
                else "skip cancel: 不下单 (default keep pending; set pa_pending_action=cancel to withdraw)"
            ),
            reason_code="cancel_pending_skipped",
        )
        logger.info(
            "MT5 bridge: 不下单 — keeping PA pending (pa_pending_action=%s, record %s)",
            action or "default",
            record_id or "?",
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("MT5 cancel pending on no_order failed: %s", exc)


def write_inbox_json(
    record_id: str,
    decision: dict[str, Any],
    *,
    symbol: str = "",
    timeframe: str = "",
) -> Path | None:
    """Drop decision JSON for ``watch-inbox`` / ``serve`` (low coupling)."""
    if not is_tradable_decision(decision):
        return None
    MT5_SIGNALS_INBOX_DIR.mkdir(parents=True, exist_ok=True)
    dec = dict(decision)
    dec.setdefault("decision_id", record_id)
    written_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "record_id": record_id,
        "symbol": symbol,
        "timeframe": timeframe,
        "written_at": written_at,
        "decision": dec,
    }
    path = MT5_SIGNALS_INBOX_DIR / f"{record_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    register_inbox_written(
        record_id,
        symbol=symbol,
        timeframe=timeframe,
        decision=dec,
        inbox_path=str(path),
    )
    logger.info("MT5 inbox written: %s", path.name)
    return path


def try_process_inbox_immediately(settings: Any, inbox_path: Path) -> None:
    """Run gate+execute right after Stage2 (same IPC rules as serve)."""
    cfg = getattr(settings, "mt5_execution", None)
    if cfg is None or not getattr(cfg, "enabled", False):
        return
    if not getattr(cfg, "execute_inbox_immediately", True):
        return
    if not inbox_path.is_file():
        return
    try:
        from pa_agent.config.paths import SETTINGS_JSON_PATH
        from pa_agent.config.settings import load_settings
        from pa_agent.mt5_bridge.inbox_worker import process_inbox_file
        from pa_agent.mt5_bridge.ipc_lock import mt5_ipc_lock
        from pa_agent.mt5_bridge.session import Mt5Session

        root = load_settings(SETTINGS_JSON_PATH)
        with mt5_ipc_lock(timeout_s=45.0):
            sess = Mt5Session(terminal_path=getattr(cfg, "terminal_path", ""))
            try:
                sess.connect()
                msg = process_inbox_file(inbox_path, settings=cfg, session=sess)
                logger.info("MT5 inbox immediate: %s", msg)
            finally:
                sess.disconnect()
    except Exception as exc:  # noqa: BLE001
        logger.warning("MT5 inbox immediate failed (serve may retry): %s", exc)
