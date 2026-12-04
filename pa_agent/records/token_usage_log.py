"""Append per-analysis LLM token usage to logs/token_usage.jsonl."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from pa_agent.config.paths import TOKEN_USAGE_LOG_PATH


def format_usage_summary(usage: dict[str, Any] | None) -> str:
    """Human-readable one-liner for console logs."""
    u = usage or {}
    prompt = int(u.get("prompt_tokens") or 0)
    cached = int(u.get("cached_prompt_tokens") or 0)
    completion = int(u.get("completion_tokens") or 0)
    total = int(u.get("total_tokens") or 0) or (prompt + completion)
    if not (prompt or completion or total):
        return "tokens: (无数据)"
    hit_pct = (cached / prompt * 100.0) if prompt else 0.0
    return (
        f"tokens: prompt={prompt} cached={cached} ({hit_pct:.1f}%) "
        f"completion={completion} total={total}"
    )


def append_analysis_token_usage(
    record: Any,
    *,
    model: str,
    symbol: str,
    timeframe: str,
) -> dict[str, Any]:
    """Write one JSONL row; return the usage dict used."""
    usage = getattr(record, "usage_total", None) or {}
    if not isinstance(usage, dict):
        usage = {}

    prompt = int(usage.get("prompt_tokens") or 0)
    cached = int(usage.get("cached_prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    total = int(usage.get("total_tokens") or 0) or (prompt + completion)

    row = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "record_id": getattr(record, "record_id", None),
        "symbol": symbol,
        "timeframe": timeframe,
        "model": model,
        "prompt_tokens": prompt,
        "cached_prompt_tokens": cached,
        "cache_miss_tokens": max(0, prompt - cached),
        "completion_tokens": completion,
        "total_tokens": total,
    }
    if getattr(record, "exception", None):
        row["exception"] = str(record.exception)

    TOKEN_USAGE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with TOKEN_USAGE_LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row