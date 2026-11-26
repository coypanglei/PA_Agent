"""Hourly PA + MT5 bridge health check and gate-reject reasonableness triage.

Examples::

    python tools/pa_hourly_health_check.py
    python tools/pa_hourly_health_check.py --hours 1 --save
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.config.paths import (  # noqa: E402
    LOG_FILE_PATH,
    LOGS_DIR,
    MT5_EXECUTION_LOG_PATH,
    MT5_SIGNALS_INBOX_DIR,
)
from pa_agent.mt5_bridge.execution_report import (  # noqa: E402
    _event_type,
    _parse_ts,
    _reason_code,
    load_jsonl_events,
)


def _log_freshness(path: Path, *, since: datetime) -> dict[str, Any]:
    if not path.is_file():
        return {"path": str(path), "exists": False, "ok": False}
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return {
        "path": str(path.name),
        "exists": True,
        "mtime_utc": mtime.isoformat(),
        "ok": mtime >= since,
    }


def _inbox_pending() -> list[dict[str, Any]]:
    inbox = MT5_SIGNALS_INBOX_DIR
    if not inbox.is_dir():
        return []
    now = datetime.now(timezone.utc)
    out: list[dict[str, Any]] = []
    for path in inbox.glob("*.json"):
        age_s = (now - datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)).total_seconds()
        out.append({"name": path.name, "age_sec": round(age_s, 1)})
    return sorted(out, key=lambda x: -x["age_sec"])


def _mt5_status_ok() -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "pa_mt5_bridge.py"), "status"],
            capture_output=True,
            text=True,
            timeout=45,
            cwd=str(ROOT),
        )
        text = (proc.stdout or "") + (proc.stderr or "")
        if proc.returncode != 0:
            return False, text.strip()[:500] or f"exit {proc.returncode}"
        low = text.lower()
        ok = "connected" in low and "true" in low.split("connected")[-1][:20]
        return ok, text.strip()[:800]
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def _is_resting_limit(dec: dict[str, Any], ctx: dict[str, Any] | None) -> bool | None:
    if not ctx or dec.get("order_type") != "限价单":
        return None
    try:
        entry = float(dec.get("entry_price"))
        bid = float(ctx["bid"])
        ask = float(ctx["ask"])
        tick = float(ctx.get("tick") or 0.01)
    except (TypeError, ValueError, KeyError):
        return None
    direction = str(dec.get("order_direction") or "")
    if "多" in direction or "long" in direction.lower():
        return entry < ask - tick
    if "空" in direction or "short" in direction.lower():
        return entry > bid + tick
    return None


def _classify_gate_reject(row: dict[str, Any]) -> str:
    """Return: expected | suspicious | infra | unknown."""
    code = _reason_code(row)
    if code == "gate_context_unavailable":
        return "infra"
    intent = row.get("decision_intent") if isinstance(row.get("decision_intent"), dict) else {}
    gate = row.get("gate") if isinstance(row.get("gate"), dict) else {}
    ctx = gate.get("context") if isinstance(gate.get("context"), dict) else None
    resting = _is_resting_limit(intent, ctx)

    if code == "gate_limit_crossed" and resting is True:
        return "suspicious"
    if code == "gate_entry_deviation" and resting is True:
        return "suspicious"
    if code == "gate_k1_stop_invalidated" and resting is True and ctx:
        try:
            sl = float(intent.get("stop_loss_price"))
            bid = float(ctx["bid"])
            ask = float(ctx["ask"])
            tick = float(ctx.get("tick") or 0.01)
            direction = str(intent.get("order_direction") or "")
            if "多" in direction and ask > sl + tick:
                return "suspicious"
            if "空" in direction and bid < sl - tick:
                return "suspicious"
        except (TypeError, ValueError):
            pass
    if code.startswith("gate_"):
        return "expected"
    return "unknown"


def _alerts(summary: dict[str, Any]) -> list[str]:
    alerts: list[str] = []
    if summary.get("mt5_status_ok") is False:
        alerts.append("P0: MT5 status check failed")
    if summary.get("gate_context_unavailable", 0) >= 3:
        alerts.append("P0: gate_context_unavailable >= 3 in window")
    pending = summary.get("inbox_pending") or []
    stale = [p for p in pending if p.get("age_sec", 0) > 300]
    if stale:
        alerts.append(f"P1: inbox stale pending ({len(stale)} file(s))")
    if summary.get("suspicious_rejects", 0) >= 2:
        alerts.append("P1: >=2 suspicious gate_reject(s) — review gate rules / prompt")
    if not summary.get("pa_log_ok") and summary.get("expect_activity"):
        alerts.append("P2: pa_agent.log quiet in window (check PA GUI)")
    return alerts


def build_health_summary(*, hours: float = 1.0) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    events = load_jsonl_events(MT5_EXECUTION_LOG_PATH, since=since)

    by_event: dict[str, int] = {}
    for e in events:
        t = _event_type(e)
        by_event[t] = by_event.get(t, 0) + 1

    rejects = [e for e in events if _event_type(e) == "gate_reject"]
    suspicious = [e for e in rejects if _classify_gate_reject(e) == "suspicious"]
    infra = [e for e in rejects if _classify_gate_reject(e) == "infra"]

    mt5_ok, mt5_snippet = _mt5_status_ok()
    pending = _inbox_pending()

    # Heuristic: if any execution event, expect PA log touch
    expect_activity = by_event.get("inbox_written", 0) > 0 or by_event.get("cancel_pending_on_no_order", 0) > 0

    summary: dict[str, Any] = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "window_hours": hours,
        "events_total": len(events),
        "by_event": by_event,
        "inbox_written": by_event.get("inbox_written", 0),
        "gate_reject": by_event.get("gate_reject", 0),
        "inbox_execute_ok": sum(
            1
            for e in events
            if _event_type(e) == "inbox_execute" and e.get("ok") is True
        ),
        "gate_context_unavailable": sum(1 for e in infra),
        "suspicious_rejects": len(suspicious),
        "suspicious_records": [
            {
                "record_id": e.get("record_id"),
                "reason_code": _reason_code(e),
                "message": (e.get("message") or "")[:200],
            }
            for e in suspicious[:10]
        ],
        "inbox_pending": pending,
        "mt5_status_ok": mt5_ok,
        "mt5_status_snippet": mt5_snippet[:400],
        "pa_log_ok": _log_freshness(LOG_FILE_PATH, since=since).get("ok"),
        "serve_log_ok": _log_freshness(LOGS_DIR / "mt5_serve.log", since=since).get("ok"),
        "expect_activity": expect_activity,
    }
    summary["alerts"] = _alerts(summary)
    summary["overall_ok"] = len(summary["alerts"]) == 0
    return summary


def _markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# PA hourly health check",
        "",
        f"- Window: last **{summary['window_hours']}** h (UTC `{summary['ts_utc']}`)",
        f"- Overall: **{'OK' if summary['overall_ok'] else 'ATTENTION'}**",
        "",
        "## Activity",
        "",
        f"- Events: {summary['events_total']}",
        f"- inbox_written: {summary['inbox_written']} | gate_reject: {summary['gate_reject']} | execute_ok: {summary['inbox_execute_ok']}",
        f"- suspicious gate_reject: {summary['suspicious_rejects']} | gate_context_unavailable: {summary['gate_context_unavailable']}",
        "",
        "## Infrastructure",
        "",
        f"- MT5 status: {'OK' if summary['mt5_status_ok'] else 'FAIL'}",
        f"- pa_agent.log fresh: {summary['pa_log_ok']}",
        f"- mt5_serve.log fresh: {summary['serve_log_ok']}",
        f"- inbox pending: {len(summary['inbox_pending'])}",
        "",
    ]
    if summary["alerts"]:
        lines.extend(["## Alerts", ""])
        for a in summary["alerts"]:
            lines.append(f"- {a}")
        lines.append("")
    if summary["suspicious_records"]:
        lines.extend(["## Suspicious rejects (sample)", ""])
        for row in summary["suspicious_records"]:
            lines.append(f"- `{row['record_id']}` — {row['reason_code']}: {row['message']}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description="PA hourly health + gate reject triage")
    p.add_argument("--hours", type=float, default=1.0, help="Lookback window (default 1h)")
    p.add_argument("--save", action="store_true", help="Append JSONL + write markdown report")
    args = p.parse_args()

    summary = build_health_summary(hours=args.hours)
    print(_markdown(summary))

    if args.save:
        health_dir = LOGS_DIR / "health"
        health_dir.mkdir(parents=True, exist_ok=True)
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        jsonl_path = health_dir / f"pa_hourly_{day}.jsonl"
        with jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(summary, ensure_ascii=False) + "\n")
        report_dir = LOGS_DIR / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        md_path = report_dir / f"pa_hourly_{stamp}.md"
        md_path.write_text(_markdown(summary), encoding="utf-8")
        print(f"\nAppended: {jsonl_path}", file=sys.stderr)
        print(f"Saved: {md_path}", file=sys.stderr)

    return 0 if summary["overall_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
