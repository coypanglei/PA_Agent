"""Pick decision bars for the two model tests. Does not call the model."""
from __future__ import annotations

from datetime import datetime

from pa_agent.backtest.replay import CollapsedPlan, last_closed_index
from pa_agent.data.base import KlineBar
from pa_agent.data.bar_close_wait import timeframe_to_seconds


def _tf_ms(timeframe: str) -> int:
    seconds = timeframe_to_seconds(timeframe)
    if not seconds:
        raise ValueError(f"unsupported timeframe {timeframe}")
    return int(seconds * 1000)


def compare_bar_indices(
    plans: list[CollapsedPlan],
    bars_asc: list[KlineBar],
    timeframe: str,
    *,
    steps: int,
    warmup: int,
) -> list[int]:
    """Historical decision times, one per collapsed plan, capped at `steps`."""
    from pa_agent.backtest.history import decision_ms_local

    tf_ms = _tf_ms(timeframe)
    out: list[int] = []
    for plan in plans:
        idx = last_closed_index(bars_asc, decision_ms_local(plan.signal.record_time), tf_ms)
        if idx is None or idx + 1 < warmup:
            continue
        out.append(idx)
        if len(out) >= steps:
            break
    return out


def sparse_bar_indices(
    bars_asc: list[KlineBar],
    timeframe: str,
    *,
    steps: int,
    warmup: int,
    holdout_days: int = 28,
) -> list[int]:
    """Evenly spaced closed bars, leaving the last `holdout_days` untouched."""
    if steps <= 0 or len(bars_asc) <= warmup:
        return []
    tf_ms = _tf_ms(timeframe)
    last_ms = int(bars_asc[-1].ts_open)
    cutoff = last_ms - holdout_days * 86_400_000
    usable = [i for i, b in enumerate(bars_asc) if i + 1 >= warmup and int(b.ts_open) <= cutoff]
    if not usable:
        return []
    if len(usable) <= steps:
        return usable
    if steps == 1:
        return [usable[len(usable) // 2]]
    picked: list[int] = []
    for n in range(steps):
        pos = round(n * (len(usable) - 1) / (steps - 1))
        idx = usable[pos]
        if not picked or idx - picked[-1] >= max(1, tf_ms and 1):
            picked.append(idx)
    # de-duplicate while keeping order
    seen: list[int] = []
    for idx in picked:
        if not seen or idx != seen[-1]:
            seen.append(idx)
    return seen[:steps]


def day_bar_indices(
    bars_asc: list[KlineBar],
    *,
    day: str,
    warmup: int,
) -> list[int]:
    """Every closed bar whose open time falls on local calendar `day` (YYYY-MM-DD)."""
    target = datetime.strptime(day.strip(), "%Y-%m-%d").date()
    out: list[int] = []
    for i, bar in enumerate(bars_asc):
        if i + 1 < warmup:
            continue
        bar_day = datetime.fromtimestamp(int(bar.ts_open) / 1000).date()
        if bar_day == target:
            out.append(i)
    return out
