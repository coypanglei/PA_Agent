"""Align K-line history to decision timestamps."""
from __future__ import annotations

from datetime import datetime
from typing import Sequence

from pa_agent.data.base import KlineBar


def bars_oldest_first(bars_newest_first: Sequence[KlineBar]) -> list[KlineBar]:
    closed = [b for b in bars_newest_first if bool(getattr(b, "closed", True))]
    return sorted(closed, key=lambda b: int(b.ts_open))


def decision_ms_local(record_time: datetime) -> int:
    """Naive CSV times → local epoch ms (same convention as UI logging)."""
    return int(record_time.timestamp() * 1000)


def index_at_or_before(bars_asc: Sequence[KlineBar], ts_ms: int) -> int | None:
    """Index of last bar with ts_open <= ts_ms."""
    if not bars_asc:
        return None
    idx: int | None = None
    for i, b in enumerate(bars_asc):
        if int(b.ts_open) <= ts_ms:
            idx = i
        else:
            break
    return idx


def forward_closed_bars(
    bars_asc: Sequence[KlineBar],
    *,
    after_index: int,
) -> list[KlineBar]:
    start = after_index + 1
    if start >= len(bars_asc):
        return []
    return list(bars_asc[start:])
