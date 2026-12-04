"""Structured MT5 execution audit: JSONL timeline + per-decision sidecar."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pa_agent.config.paths import MT5_AUDIT_DIR, MT5_EXECUTION_LOG_PATH
from pa_agent.util.trade_metrics import compute_risk_reward

_SIDEcar_VERSION = 1


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def decision_snapshot(decision: dict[str, Any]) -> dict[str, Any]:
    """Minimal PA intent fields for audit / compliance."""
    snap: dict[str, Any] = {
        "order_type": decision.get("order_type"),
        "order_direction": decision.get("order_direction"),
        "entry_price": decision.get("entry_price"),
        "stop_loss_price": decision.get("stop_loss_price"),
        "take_profit_price": decision.get("take_profit_price"),
        "take_profit_price_2": decision.get("take_profit_price_2"),
        "estimated_win_rate": decision.get("estimated_win_rate"),
        "decision_id": decision.get("decision_id"),
    }
    try:
        entry = float(decision.get("entry_price"))
        sl = float(decision.get("stop_loss_price"))
        tp = float(decision.get("take_profit_price"))
        rr = compute_risk_reward(entry, tp, sl, decision.get("order_direction"))
        if rr is not None:
            snap["rr_at_decision"] = float(rr["ratio"])
            snap["rr_at_decision_text"] = rr.get("ratio_text")
    except (TypeError, ValueError):
        pass
    return snap


def reason_code_from_message(message: str) -> str:
    """Map free-text bridge/gate messages to stable codes for reporting."""
    msg = (message or "").strip()
    low = msg.lower()
    if low.startswith("gate:"):
        if "disabled" in low:
            return "gate_disabled"
        if "k1 low" in low or "k1 high" in low:
            return "gate_k1_stop_invalidated"
        if "entry dev" in low and "atr" in low:
            return "gate_entry_deviation"
        if "crossed" in low:
            return "gate_limit_crossed"
        if "rr " in low and "< min" in low:
            return "gate_rr_below_min"
        if "trader equation" in low:
            return "gate_trader_equation"
        if "estimated_win_rate" in low:
            return "gate_missing_win_rate"
        if "invalid geometry" in low:
            return "gate_invalid_geometry"
        if "unavailable" in low:
            return "gate_context_unavailable"
        if "unknown order_direction" in low:
            return "gate_unknown_direction"
        if "invalid entry" in low:
            return "gate_invalid_prices"
        if "stop risk" in low and "below minimum" in low:
            return "gate_stop_too_tight"
        if "ok exec_entry" in low:
            return "gate_ok"
        return "gate_other"
    if "margin_level" in low:
        return "exec_margin_level"
    if "position(s) already open" in low or "skip:" in low and "open" in low:
        return "exec_not_flat"
    if "max positions" in low:
        return "exec_max_positions"
    if "lot size" in low:
        return "exec_lot_size"
    if "account_info" in low:
        return "exec_no_account"
    if "no tick" in low:
        return "exec_no_tick"
    if "retcode" in low or "限价单" in msg or "市价单" in msg:
        return "exec_broker_ok" if "failed" not in low else "exec_broker_fail"
    if "skip (not tradable" in low:
        return "inbox_not_tradable"
    return "other"


def _sidecar_path(record_id: str) -> Path:
    MT5_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in record_id)
    return MT5_AUDIT_DIR / f"{safe}.json"


def load_execution_sidecar(record_id: str) -> dict[str, Any]:
    """Public read of per-decision MT5 audit sidecar (records/mt5_audit/)."""
    return _load_sidecar(record_id)


def plan_never_resting_on_broker(record_id: str) -> tuple[bool, str]:
    """True when inbox was tradable but serve never placed a successful order."""
    doc = _load_sidecar(record_id)
    events: list[dict[str, Any]] = list(doc.get("events") or [])
    inbox_tradable = False
    executed_ok = False
    last_gate_reason = ""
    for ev in events:
        et = str(ev.get("event") or "")
        if et == "inbox_written":
            intent = ev.get("decision_intent") or {}
            if intent.get("order_type") in ("限价单", "突破单", "市价单"):
                inbox_tradable = True
        if et == "inbox_execute" and ev.get("ok") is True:
            executed_ok = True
        if et in ("gate_reject", "inbox_execute_fail") and ev.get("ok") is False:
            gate = ev.get("gate") or {}
            if gate.get("allowed") is False or et == "gate_reject":
                code = str(ev.get("reason_code") or "").strip()
                last_gate_reason = code or reason_code_from_message(str(ev.get("message") or ""))
    if executed_ok:
        return False, ""
    latest_ex = (doc.get("latest") or {}).get("execute") or {}
    if latest_ex.get("ok") is False:
        code = str(latest_ex.get("reason_code") or "").strip()
        if code.startswith("gate_") or code in ("gate_reject",):
            last_gate_reason = last_gate_reason or code
            inbox_tradable = True
    if inbox_tradable and last_gate_reason:
        label = last_gate_reason.replace("gate_", "")
        return (
            True,
            f"上一轮限价/突破方案未挂上 MT5（闸门：{label}），视为未成交计划失效，"
            "须按本轮重估，不得写「仍等待上一轮限价」。",
        )
    return False, ""


def _load_sidecar(record_id: str) -> dict[str, Any]:
    path = _sidecar_path(record_id)
    if not path.is_file():
        return {
            "version": _SIDEcar_VERSION,
            "record_id": record_id,
            "events": [],
            "compliance": {"strict": True, "violations": []},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def _save_sidecar(record_id: str, doc: dict[str, Any]) -> None:
    doc["record_id"] = record_id
    doc["version"] = _SIDEcar_VERSION
    doc["updated_at"] = _utc_now()
    if "created_at" not in doc:
        doc["created_at"] = doc["updated_at"]
    path = _sidecar_path(record_id)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def append_event(payload: dict[str, Any]) -> None:
    """Append one JSONL event (legacy fields preserved)."""
    MT5_EXECUTION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    row = dict(payload)
    row.setdefault("ts", _utc_now())
    if "reason_code" not in row and row.get("message"):
        row["reason_code"] = reason_code_from_message(str(row["message"]))
    line = json.dumps(row, ensure_ascii=False)
    with MT5_EXECUTION_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    try:
        from pa_agent.mt5_bridge.execution_store import insert_execution_event

        insert_execution_event(row)
    except Exception:
        pass


def _merge_sidecar_event(record_id: str, event: dict[str, Any], *, latest_key: str | None) -> None:
    doc = _load_sidecar(record_id)
    events: list[dict[str, Any]] = list(doc.get("events") or [])
    events.append(event)
    doc["events"] = events[-200:]
    if latest_key:
        latest = dict(doc.get("latest") or {})
        latest[latest_key] = {k: v for k, v in event.items() if k != "ts"}
        doc["latest"] = latest
    _save_sidecar(record_id, doc)


def register_inbox_written(
    record_id: str,
    *,
    symbol: str,
    timeframe: str,
    decision: dict[str, Any],
    inbox_path: str,
) -> None:
    """Called when Stage2 writes records/mt5_inbox/{record_id}.json."""
    written_at = _utc_now()
    intent = decision_snapshot(decision)
    doc = _load_sidecar(record_id)
    doc["symbol"] = symbol
    doc["timeframe"] = timeframe
    doc["decision_intent"] = intent
    doc["inbox_written_at"] = written_at
    doc["inbox_path"] = inbox_path
    _save_sidecar(record_id, doc)
    append_event(
        {
            "event": "inbox_written",
            "record_id": record_id,
            "symbol": symbol,
            "timeframe": timeframe,
            "decision_intent": intent,
            "inbox_path": inbox_path,
        }
    )


def evaluate_compliance(
    doc: dict[str, Any],
    *,
    min_rr: float | None = None,
) -> dict[str, Any]:
    """Heuristic strictness: intent vs gate vs broker outcome."""
    violations: list[str] = []
    latest = doc.get("latest") or {}
    gate = latest.get("gate") or {}
    execute = latest.get("execute") or {}
    intent = doc.get("decision_intent") or {}

    if execute.get("ok") and gate.get("allowed") is False:
        violations.append("broker_ok_but_gate_denied")

    if gate.get("allowed") and execute.get("ok"):
        rr_exec = execute.get("rr_at_exec")
        if isinstance(rr_exec, dict) and min_rr is not None:
            try:
                if float(rr_exec.get("ratio", 0)) < min_rr - 1e-9:
                    violations.append("rr_at_exec_below_min_rr")
            except (TypeError, ValueError):
                pass
        for field in ("entry_price", "stop_loss_price", "take_profit_price"):
            if intent.get(field) is None and execute.get("decision_at_exec", {}).get(field) is None:
                continue
        # Large silent entry change without market conversion logged
        at_exec = execute.get("decision_at_exec") or {}
        if intent.get("order_type") == "限价单" and at_exec.get("order_type") == "市价单":
            pass  # gate limit→market is allowed
        elif intent.get("entry_price") is not None and at_exec.get("entry_price") is not None:
            try:
                d_entry = float(intent["entry_price"])
                x_entry = float(at_exec["entry_price"])
                if abs(d_entry - x_entry) > max(0.5, d_entry * 0.0005):
                    if gate.get("reason_code") not in ("gate_ok", "gate_disabled"):
                        violations.append("entry_price_changed_without_gate_ok")
            except (TypeError, ValueError):
                pass

    strict = len(violations) == 0
    return {"strict": strict, "violations": violations}


def refresh_sidecar_compliance(record_id: str, *, min_rr: float | None = None) -> None:
    doc = _load_sidecar(record_id)
    doc["compliance"] = evaluate_compliance(doc, min_rr=min_rr)
    _save_sidecar(record_id, doc)


def log_inbox_execution(
    record_id: str,
    *,
    symbol: str,
    inbox_payload: dict[str, Any] | None,
    result: Any,
    audit: dict[str, Any] | None,
    dry_run: bool,
) -> None:
    """After serve processes one inbox file."""
    gate = (audit or {}).get("gate") or {}
    intent = (audit or {}).get("decision_intent") or {}
    if inbox_payload and not intent:
        dec = inbox_payload.get("decision")
        if isinstance(dec, dict):
            intent = decision_snapshot(dec)

    reason = gate.get("reason_code") or reason_code_from_message(result.message)
    event_type = "gate_reject" if not result.ok and gate.get("allowed") is False else (
        "inbox_execute" if result.ok else "inbox_execute_fail"
    )

    row: dict[str, Any] = {
        "event": event_type,
        "source": "inbox",
        "record_id": record_id,
        "symbol": symbol,
        "ok": result.ok,
        "dry_run": dry_run,
        "message": result.message,
        "reason_code": reason,
        "volume": result.volume,
        "retcode": result.retcode,
        "order_ticket": result.order_ticket,
        "decision_intent": intent,
        "gate": gate,
        "decision_at_exec": (audit or {}).get("decision_at_exec"),
        "rr_at_exec": (audit or {}).get("rr_at_exec"),
    }
    if inbox_payload:
        row["timeframe"] = inbox_payload.get("timeframe")
        if inbox_payload.get("written_at"):
            row["inbox_written_at"] = inbox_payload.get("written_at")

    ts = _utc_now()
    row["ts"] = ts
    if inbox_payload and inbox_payload.get("written_at"):
        try:
            w = datetime.fromisoformat(str(inbox_payload["written_at"]).replace("Z", "+00:00"))
            ex = datetime.fromisoformat(ts)
            row["latency_sec"] = round((ex - w).total_seconds(), 2)
        except (ValueError, TypeError):
            pass

    append_event(row)

    doc = _load_sidecar(record_id)
    if intent:
        doc.setdefault("decision_intent", intent)
    if symbol:
        doc["symbol"] = symbol
    if inbox_payload and inbox_payload.get("timeframe"):
        doc["timeframe"] = inbox_payload.get("timeframe")
    events: list[dict[str, Any]] = list(doc.get("events") or [])
    events.append(row)
    doc["events"] = events[-200:]
    latest = dict(doc.get("latest") or {})
    latest["execute"] = {
        k: v
        for k, v in row.items()
        if k
        in (
            "ok",
            "message",
            "reason_code",
            "volume",
            "retcode",
            "order_ticket",
            "decision_at_exec",
            "rr_at_exec",
            "latency_sec",
        )
    }
    if gate:
        latest["gate"] = gate
    doc["latest"] = latest
    _save_sidecar(record_id, doc)
    refresh_sidecar_compliance(record_id, min_rr=(audit or {}).get("min_rr"))


def log_inbox_skip_not_tradable(record_id: str, *, message: str, decision: dict[str, Any]) -> None:
    intent = decision_snapshot(decision)
    row = {
        "event": "inbox_skip",
        "record_id": record_id,
        "ok": False,
        "message": message,
        "reason_code": "inbox_not_tradable",
        "decision_intent": intent,
    }
    append_event(row)
    doc = _load_sidecar(record_id)
    doc["decision_intent"] = intent
    _merge_sidecar_event(record_id, row, latest_key="execute")


def log_cancel_pending(
    *,
    symbol: str,
    cancelled: int,
    dry_run: bool,
    record_id: str | None = None,
    message: str | None = None,
    reason_code: str | None = None,
) -> None:
    row = {
        "event": "cancel_pending_on_no_order",
        "symbol": symbol,
        "cancelled": cancelled,
        "dry_run": dry_run,
        "ok": True,
        "message": message or f"cancelled {cancelled} pending",
        "reason_code": reason_code or "cancel_pending",
    }
    if record_id:
        row["record_id"] = record_id
    append_event(row)


def log_trail_sl_eval(
    plan_id: str,
    *,
    symbol: str,
    phase: str,
    bar_time: int,
    current_sl: float,
    floor_sl: float,
    proposed_sl: float | None,
    profit_r: float | None,
    atr_mult: float,
    tier_lo: float | None,
    outcome: str,
    ticket: int | None = None,
    ok: bool | None = None,
    trail_detail: dict[str, Any] | None = None,
) -> None:
    """One row per 15m bar evaluated (for optimize trail tiers / ATR mult)."""
    if ok is None:
        ok = outcome == "applied"
    row: dict[str, Any] = {
        "event": "trail_sl_eval",
        "record_id": plan_id,
        "plan_id": plan_id,
        "symbol": symbol,
        "ok": ok,
        "reason_code": outcome,
        "message": (
            f"plan {plan_id}: {phase} bar={bar_time} outcome={outcome} "
            f"sl={current_sl}->{proposed_sl or current_sl}"
        ),
        "phase": phase,
        "bar_time": bar_time,
        "current_sl": current_sl,
        "floor_sl": floor_sl,
        "proposed_sl": proposed_sl,
        "profit_r": profit_r,
        "atr_mult": atr_mult,
        "tier_lo_r": tier_lo,
        "outcome": outcome,
        "ticket": ticket,
    }
    if trail_detail:
        row["trail_detail"] = trail_detail
    append_event(row)


def log_plan_management(
    plan_id: str,
    message: str,
    *,
    symbol: str = "",
) -> None:
    """Trail / TP1 partial / plan lifecycle from position_manager."""
    code = "plan_other"
    event = "plan_manage"
    if "TP1 partial" in message:
        code = "tp1_partial_close"
        event = "tp1_partial_close"
    elif "trail SL" in message:
        code = "trail_sl_update"
        event = "trail_sl_update"
    elif "breakeven" in message.lower():
        code = "trail_breakeven"
        event = "trail_breakeven"
    elif "plan removed" in message or "closed — plan" in message:
        code = "plan_closed"
        event = "plan_closed"

    row = {
        "event": event,
        "record_id": plan_id,
        "plan_id": plan_id,
        "symbol": symbol,
        "ok": True,
        "message": message,
        "reason_code": code,
    }
    append_event(row)
    if plan_id:
        _merge_sidecar_event(plan_id, row, latest_key=None)


def log_plan_outcome(
    plan_id: str,
    *,
    symbol: str,
    lane_id: str | None,
    magic: int,
    outcome: dict[str, Any],
) -> None:
    """One row per finished plan: fill, exit, net PnL, R, exit reason (from MT5 deal history).

    ``outcome["status"] == "never_filled"`` marks a pending that disappeared without a fill,
    which ``plan_closed`` alone cannot distinguish from a real exit.
    """
    row = {
        "event": "plan_outcome",
        "record_id": plan_id,
        "plan_id": plan_id,
        "symbol": symbol,
        "lane_id": lane_id,
        "magic": magic,
        "ok": True,
        "reason_code": "plan_outcome",
        "message": f"plan {plan_id}: outcome {outcome.get('status')} net={outcome.get('net')}",
        "outcome": outcome,
    }
    append_event(row)
    if plan_id:
        _merge_sidecar_event(plan_id, row, latest_key="outcome")


def parse_plan_message(message: str) -> tuple[str | None, str]:
    m = re.match(r"plan\s+([^:]+):\s*(.+)", message.strip())
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return None, message
