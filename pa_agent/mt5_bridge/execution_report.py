"""Aggregate MT5 execution audit JSONL + sidecars into a human-readable report."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pa_agent.config.paths import (
    MT5_AUDIT_DIR,
    MT5_EXECUTION_LOG_PATH,
    MT5_EXECUTION_REPORT_DIR,
    MT5_SIGNALS_INBOX_DIR,
    SETTINGS_JSON_PATH,
)
from pa_agent.config.settings import load_settings
from pa_agent.mt5_bridge.execution_audit import reason_code_from_message


def _parse_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def _event_type(row: dict[str, Any]) -> str:
    if row.get("event"):
        return str(row["event"])
    if row.get("action") == "cancel_pending_on_no_order":
        return "cancel_pending_on_no_order"
    if row.get("source") == "inbox":
        return "inbox_execute"
    return "unknown"


def _reason_code(row: dict[str, Any]) -> str:
    if row.get("reason_code"):
        return str(row["reason_code"])
    return reason_code_from_message(str(row.get("message") or ""))


def load_jsonl_events(
    path: Path,
    *,
    since: datetime | None = None,
) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        ts = _parse_ts(row.get("ts"))
        if since is not None and ts is not None and ts < since:
            continue
        row["_parsed_ts"] = ts
        out.append(row)
    return out


def load_sidecars(*, since: datetime | None = None) -> list[dict[str, Any]]:
    if not MT5_AUDIT_DIR.is_dir():
        return []
    docs: list[dict[str, Any]] = []
    for path in sorted(MT5_AUDIT_DIR.glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        ts = _parse_ts(doc.get("updated_at") or doc.get("created_at"))
        if since is not None and ts is not None and ts < since:
            continue
        docs.append(doc)
    return docs


def _count_inbox_archives(since: datetime | None) -> tuple[int, int]:
    processed = skipped = 0
    for sub, counter in ((MT5_SIGNALS_INBOX_DIR / "processed", "p"), (MT5_SIGNALS_INBOX_DIR / "skipped", "s")):
        if not sub.is_dir():
            continue
        for path in sub.glob("*.json"):
            ts = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            if since is not None and ts < since:
                continue
            if counter == "p":
                processed += 1
            else:
                skipped += 1
    return processed, skipped


def build_report_markdown(*, days: float = 7.0) -> str:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    settings = load_settings(SETTINGS_JSON_PATH)
    min_rr = float(settings.risk.min_rr)

    events = load_jsonl_events(MT5_EXECUTION_LOG_PATH, since=since)
    sidecars = load_sidecars(since=since)
    proc_n, skip_n = _count_inbox_archives(since)

    by_event = Counter(_event_type(e) for e in events)
    by_reason = Counter(_reason_code(e) for e in events)

    inbox_written = sum(1 for e in events if _event_type(e) == "inbox_written")
    gate_reject = sum(1 for e in events if _event_type(e) == "gate_reject")
    exec_ok = sum(
        1
        for e in events
        if _event_type(e) in ("inbox_execute", "inbox_execute_fail") and e.get("ok") is True
    )
    exec_fail = sum(
        1
        for e in events
        if _event_type(e) in ("inbox_execute", "inbox_execute_fail", "gate_reject") and e.get("ok") is False
    )

    latencies = [
        float(e["latency_sec"])
        for e in events
        if e.get("latency_sec") is not None and _event_type(e) in ("inbox_execute", "inbox_execute_fail")
    ]
    latencies.sort()

    strict_n = sum(1 for d in sidecars if (d.get("compliance") or {}).get("strict") is True)
    loose_n = len(sidecars) - strict_n

    lines: list[str] = [
        f"# PA → MT5 执行审计报告",
        "",
        f"- 窗口：最近 **{days:g}** 天（UTC `{since.isoformat()}` 起）",
        f"- 配置：`min_rr={min_rr}`，`entry_legs_mode={settings.mt5_execution.entry_legs_mode}`",
        f"- 数据源：`{MT5_EXECUTION_LOG_PATH.name}`（{len(events)} 条）、sidecar（{len(sidecars)} 个）",
        "",
        "## 漏斗（意图 → 执行）",
        "",
        "| 阶段 | 数量 | 说明 |",
        "|------|------|------|",
        f"| inbox 写入（事件） | {inbox_written} | Stage2 写 inbox + `inbox_written` |",
        f"| inbox 归档 processed | {proc_n} | 含历史文件 mtime 在窗口内 |",
        f"| inbox 归档 skipped | {skip_n} | 闸门/不可交易/失败 |",
        f"| 执行成功 | {exec_ok} | jsonl `ok=true` |",
        f"| 执行失败/拒单 | {exec_fail} | 含 gate_reject |",
        f"| 闸门拒绝（事件） | {gate_reject} | 严格按规则未下单 |",
        "",
        "## 原因分布 Top",
        "",
    ]
    for code, n in by_reason.most_common(12):
        lines.append(f"- `{code}`: **{n}**")
    if not by_reason:
        lines.append("- （窗口内无事件）")

    lines.extend(["", "## 事件类型", ""])
    for ev, n in by_event.most_common():
        lines.append(f"- `{ev}`: {n}")

    lines.extend(["", "## 时效（inbox_written → execute）", ""])
    if latencies:
        p50 = latencies[len(latencies) // 2]
        p90 = latencies[int(len(latencies) * 0.9)]
        lines.append(f"- 样本 **{len(latencies)}** 笔：p50 **{p50:.1f}s**，p90 **{p90:.1f}s**")
        if p90 > 480:
            lines.append("- ⚠ p90 > 8min：分析/排队偏慢，闸门 skip 风险升高（见路线图 P0 #2）")
    else:
        lines.append("- 无 `latency_sec` 记录（新 inbox 需带 `written_at`）")

    lines.extend(["", "## 合规 sidecar（strict）", ""])
    lines.append(f"- strict=true: **{strict_n}** / strict=false: **{loose_n}**")
    violations = Counter()
    for d in sidecars:
        for v in (d.get("compliance") or {}).get("violations") or []:
            violations[str(v)] += 1
    if violations:
        lines.append("")
        lines.append("违规类型：")
        for v, n in violations.most_common():
            lines.append(f"- `{v}`: {n}")

    lines.extend(["", "## 近期决策摘要", ""])
    recent = sorted(
        sidecars,
        key=lambda d: d.get("updated_at") or d.get("created_at") or "",
        reverse=True,
    )[:8]
    if not recent:
        lines.append("- 无 sidecar（新决策执行后会生成 `records/mt5_audit/{record_id}.json`）")
    for d in recent:
        rid = d.get("record_id", "?")
        intent = d.get("decision_intent") or {}
        latest = d.get("latest") or {}
        ex = latest.get("execute") or {}
        gate = latest.get("gate") or {}
        comp = d.get("compliance") or {}
        lines.append(
            f"- **{rid}**: {intent.get('order_direction')}/{intent.get('order_type')} "
            f"entry={intent.get('entry_price')} → "
            f"gate={gate.get('reason_code', '—')} "
            f"exec_ok={ex.get('ok')} "
            f"strict={comp.get('strict')}"
        )

    lines.extend(
        [
            "",
            "## 如何解读「是否严格按策略」",
            "",
            "- **gate_reject / gate_k1_stop_invalidated** 等：程序按 PA+闸门规则**拒绝**下单，算合规。",
            "- **exec_ok=true** 且 sidecar **strict=true**：意图、闸门、券商结果一致。",
            "- **strict=false**：见 sidecar 的 `violations`，用于针对性改配置或闸门。",
            "",
            "生成命令：`python tools/pa_execution_report.py --days 7`",
            "",
        ]
    )
    return "\n".join(lines)


def write_report_file(*, days: float = 7.0) -> Path:
    MT5_EXECUTION_REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = MT5_EXECUTION_REPORT_DIR / f"mt5_execution_report_{stamp}.md"
    path.write_text(build_report_markdown(days=days), encoding="utf-8")
    return path
