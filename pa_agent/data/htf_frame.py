"""Fetch higher-timeframe K-line frames for program-only filtering (no LLM on HTF)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from pa_agent.data.mt5 import MT5Source
from pa_agent.data.snapshot import build_analysis_frame
from pa_agent.data.bar_close_wait import reference_now_ms
from pa_agent.data.base import KlineFrame

if TYPE_CHECKING:
    from pa_agent.config.settings import Settings

logger = logging.getLogger(__name__)


def fetch_filter_frame(
    settings: Settings,
    *,
    symbol: str | None = None,
    filter_timeframe: str | None = None,
    bar_count: int | None = None,
) -> KlineFrame | None:
    """Load closed bars for ``filter_timeframe`` (e.g. 1h). Short MT5 session."""
    general = settings.general
    cfg = settings.mt5_execution
    sym = (symbol or cfg.symbol or general.last_symbol or "XAUUSD").strip()
    tf = (filter_timeframe or general.filter_timeframe or "1h").strip()
    exec_tf = (general.execution_timeframe or general.last_timeframe or "15m").strip()
    if not getattr(general, "htf_filter_enabled", True):
        return None
    if tf == exec_tf:
        return None
    n = int(bar_count or general.analysis_bar_count or 100)
    src = MT5Source(terminal_path=cfg.terminal_path or "")
    try:
        src.connect()
        src.subscribe(sym, tf)
        bars = src.latest_snapshot(n + 2)
        now_ms = reference_now_ms(data_source=src)
        return build_analysis_frame(bars, n, sym, tf, now_ms=now_ms)
    except Exception as exc:  # noqa: BLE001
        logger.warning("HTF filter frame fetch failed (%s %s): %s", sym, tf, exc)
        return None
    finally:
        try:
            src.disconnect()
        except Exception:  # noqa: BLE001
            pass