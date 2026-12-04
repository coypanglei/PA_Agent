"""Helpers for locating prior analysis records for incremental runs."""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass
from pathlib import Path

from pa_agent.config.paths import RECORDS_PENDING_DIR
from pa_agent.data.datetime_ts import format_epoch_for_display, ts_open_to_ms
from pa_agent.data.base import KlineFrame
from pa_agent.records.schema import AnalysisRecord

_TS_EPS_MS = 1.0  # milliseconds tolerance for bar open time matching


@dataclass(frozen=True)
class IncrementalBarDelta:
    """How many closed bars appeared since a previous record."""

    new_count: int
    anchor_ts_open: float
    new_bar_ts_opens: tuple[float, ...]


def format_bar_ts(ts_open: float) -> str:
    """Format bar open time for logs/UI (server-time epoch, no local TZ shift)."""
    return format_epoch_for_display(ts_open, short=False)


def list_record_paths(directory: Path | None = None) -> list[Path]:
    """Return saved analysis record paths, newest modified first."""
    root = directory or RECORDS_PENDING_DIR
    if not root.is_dir():
        return []
    paths = [p for p in root.glob("*.json") if p.is_file()]
    paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return paths


def load_record(path: Path) -> AnalysisRecord | None:
    """Load one AnalysisRecord, returning None for unreadable legacy files."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return AnalysisRecord.model_validate(raw)
    except Exception:
        return None


def find_latest_successful_record(
    *,
    symbol: str,
    timeframe: str,
    directory: Path | None = None,
) -> AnalysisRecord | None:
    """Find the newest full successful record for a symbol/timeframe."""
    root = directory or RECORDS_PENDING_DIR
    cache_key = (str(root.resolve()), symbol, timeframe)
    try:
        dir_mtime = root.stat().st_mtime if root.is_dir() else 0.0
    except OSError:
        dir_mtime = 0.0
    cached = _LATEST_RECORD_CACHE.get(cache_key)
    if cached is not None and cached[0] == dir_mtime:
        return cached[1]

    result: AnalysisRecord | None = None
    for path in list_record_paths(directory):
        record = load_record(path)
        if record is None:
            continue
        if record.meta.symbol != symbol or record.meta.timeframe != timeframe:
            continue
        if record.exception is not None:
            continue
        if not record.stage1_diagnosis or not record.stage2_decision:
            continue
        if not record.kline_data:
            continue
        result = record
        break
    _LATEST_RECORD_CACHE[cache_key] = (dir_mtime, result)
    return result


_LATEST_RECORD_CACHE: dict[tuple[str, str, str], tuple[float, AnalysisRecord | None]] = {}


def invalidate_latest_record_cache() -> None:
    """Clear cached latest-record lookups (call after saving a new record)."""
    _LATEST_RECORD_CACHE.clear()


def compute_incremental_bar_delta(
    frame: KlineFrame,
    previous_record: AnalysisRecord,
) -> IncrementalBarDelta | None:
    """Return bars newer than the previous record's latest closed bar.

    ``frame.bars`` and ``previous_record.kline_data`` are newest-first. The anchor
    is ``kline_data[0]`` (K1 at the time of the previous analysis). New bars are
    those with ``ts_open`` strictly greater than the anchor — not merely bars
    appearing before the anchor index in the current window.
    """
    if not previous_record.kline_data:
        return None

    anchor_raw = previous_record.kline_data[0]["ts_open"]
    anchor = ts_open_to_ms(anchor_raw)

    anchor_seen = False
    new_ts: list[float] = []
    for bar in frame.bars:
        ts = ts_open_to_ms(bar.ts_open)
        if abs(ts - anchor) <= _TS_EPS_MS:
            anchor_seen = True
            continue
        if ts > anchor + _TS_EPS_MS:
            new_ts.append(bar.ts_open)

    if not anchor_seen:
        return None

    return IncrementalBarDelta(
        new_count=len(new_ts),
        anchor_ts_open=float(anchor_raw),
        new_bar_ts_opens=tuple(new_ts),
    )


def count_new_bars_since_record(
    frame: KlineFrame,
    previous_record: AnalysisRecord,
) -> int | None:
    """Backward-compatible wrapper returning only the new bar count."""
    delta = compute_incremental_bar_delta(frame, previous_record)
    if delta is None:
        return None
    return delta.new_count


def record_usable_for_incremental(
    record: AnalysisRecord | None,
    *,
    symbol: str,
    timeframe: str,
) -> bool:
    if record is None:
        return False
    if record.exception is not None:
        return False
    if not record.stage1_diagnosis or not record.stage2_decision:
        return False
    if not record.kline_data:
        return False
    if record.meta.symbol != symbol or record.meta.timeframe != timeframe:
        return False
    return True


def resolve_incremental_analysis(
    frame: KlineFrame,
    *,
    symbol: str,
    timeframe: str,
    incremental_threshold: int,
    previous_record: AnalysisRecord | None = None,
    force_incremental: bool = False,
) -> tuple[AnalysisRecord | None, int | None, str | None]:
    """Pick base record + new-bar count for incremental Stage1 (GUI / headless)."""
    if incremental_threshold <= 0 and not force_incremental:
        return None, None, None

    prev: AnalysisRecord | None = None
    if record_usable_for_incremental(previous_record, symbol=symbol, timeframe=timeframe):
        prev = previous_record
    if prev is None:
        prev = find_latest_successful_record(symbol=symbol, timeframe=timeframe)
    if prev is None:
        return None, None, None

    delta = compute_incremental_bar_delta(frame, prev)
    if delta is None:
        return None, None, None
    if not force_incremental and delta.new_count > incremental_threshold:
        return None, None, None

    anchor_label = format_bar_ts(delta.anchor_ts_open)
    if delta.new_count == 0:
        detail = f"锚定K线 {anchor_label}，无新增已收盘K线"
    elif delta.new_count == 1:
        detail = (
            f"锚定K线 {anchor_label}，新增1根 "
            f"{format_bar_ts(delta.new_bar_ts_opens[0])}"
        )
    else:
        newest = format_bar_ts(delta.new_bar_ts_opens[0])
        oldest_new = format_bar_ts(delta.new_bar_ts_opens[-1])
        detail = (
            f"锚定K线 {anchor_label}，新增{delta.new_count}根"
            f"（{oldest_new} → {newest}）"
        )
    return prev, delta.new_count, detail


def refresh_record_kline_snapshot(
    record: AnalysisRecord,
    frame: KlineFrame,
) -> AnalysisRecord:
    """Refresh stored kline_data to match the current window (advance incremental anchor).

    Used when headless skips LLM while holding exposure so the next run can still
    use incremental Stage1 (+1 bar) instead of a full prompt.
    """
    kline_data: list[dict] = []
    for bar in frame.bars:
        if dataclasses.is_dataclass(bar) and not isinstance(bar, type):
            kline_data.append(dataclasses.asdict(bar))
        else:
            kline_data.append(dict(bar.__dict__))
    meta = record.meta.model_copy(update={"bar_count": len(kline_data)})
    return record.model_copy(update={"kline_data": kline_data, "meta": meta})


def bump_incremental_anchor_record(
    frame: KlineFrame,
    *,
    symbol: str,
    timeframe: str,
    previous_record: AnalysisRecord | None = None,
) -> AnalysisRecord | None:
    """Pick a usable prior record and advance its kline anchor to ``frame``."""
    base = previous_record
    if not record_usable_for_incremental(base, symbol=symbol, timeframe=timeframe):
        base = find_latest_successful_record(symbol=symbol, timeframe=timeframe)
    if base is None:
        return None
    return refresh_record_kline_snapshot(base, frame)
