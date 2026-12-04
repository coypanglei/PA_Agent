"""Background preparation before starting the AI analysis worker."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnalysisPrepResult:
    frame: Any
    previous_record: Any | None
    incremental_new_bar_count: int | None
    incremental_detail: str | None


class AnalysisPrepWorker(QThread):
    """Build KlineFrame + incremental base lookup off the UI thread."""

    ready = pyqtSignal(object)  # AnalysisPrepResult
    failed = pyqtSignal(str)

    def __init__(
        self,
        *,
        bars_raw: list[Any],
        symbol: str,
        timeframe: str,
        bar_count: int,
        now_ms: int,
        force_incremental: bool,
        incremental_threshold: int,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._bars_raw = list(bars_raw)
        self._symbol = symbol
        self._timeframe = timeframe
        self._bar_count = bar_count
        self._now_ms = now_ms
        self._force_incremental = force_incremental
        self._incremental_threshold = incremental_threshold

    def run(self) -> None:
        try:
            from pa_agent.data.snapshot import build_display_frame
            from pa_agent.records.analysis_history import resolve_incremental_analysis

            frame = build_display_frame(
                self._bars_raw,
                self._bar_count,
                self._symbol,
                self._timeframe,
                now_ms=self._now_ms,
            )
            if frame is None:
                self.failed.emit("数据不足，无法构建分析快照")
                return

            previous = None
            incremental_new_bar_count: int | None = None
            incremental_detail: str | None = None

            if self._force_incremental or self._incremental_threshold > 0:
                previous, incremental_new_bar_count, incremental_detail = (
                    resolve_incremental_analysis(
                        frame,
                        symbol=self._symbol,
                        timeframe=self._timeframe,
                        incremental_threshold=self._incremental_threshold,
                        force_incremental=self._force_incremental,
                    )
                )

            self.ready.emit(
                AnalysisPrepResult(
                    frame=frame,
                    previous_record=previous,
                    incremental_new_bar_count=incremental_new_bar_count,
                    incremental_detail=incremental_detail,
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Analysis prep failed: %s", exc)
            self.failed.emit(str(exc))
