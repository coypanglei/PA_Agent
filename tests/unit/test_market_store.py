from __future__ import annotations

from pathlib import Path

from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame, normalize_kline_bar
from pa_agent.data.market_store import (
    compact_stage1_for_delta,
    ensure_schema,
    get_latest_analysis_run,
    save_analysis_run,
    upsert_bars_from_frame,
)
from pa_agent.records.schema import AnalysisRecord, RecordMeta


def _frame(n: int = 5) -> KlineFrame:
    bars = tuple(
        normalize_kline_bar(
            KlineBar(
                seq=i + 1,
                ts_open=1_700_000_000_000 - i * 900_000,
                open=100.0,
                high=101.0,
                low=99.0,
                close=100.5,
                volume=10.0,
                closed=True,
            )
        )
        for i in range(n)
    )
    return KlineFrame(
        symbol="XAUUSD",
        timeframe="15m",
        bars=bars,
        indicators=IndicatorBundle(
            ema20=tuple(100.0 for _ in bars),
            atr14=tuple(1.0 for _ in bars),
        ),
        snapshot_ts_local_ms=1_700_000_000_000,
    )


def test_market_store_upsert_and_run(tmp_path: Path) -> None:
    db = tmp_path / "t.sqlite"
    ensure_schema(db)
    frame = _frame()
    assert upsert_bars_from_frame(frame, db_path=db) == 5

    meta = RecordMeta(
        timestamp_local_iso="2026-01-01T00:00:00",
        timestamp_local_ms=1_700_000_000_000,
        symbol="XAUUSD",
        timeframe="15m",
        bar_count=5,
        ai_provider={},
    )
    record = AnalysisRecord(
        meta=meta,
        kline_data=[],
        htf_text="",
        stage1_messages=[],
        stage1_response=None,
        stage1_diagnosis={"cycle_position": "trading_range", "gate_result": "proceed"},
        stage2_messages=[],
        stage2_response=None,
        stage2_decision=None,
        strategy_files_used=[],
        experience_loaded=[],
        exception=None,
        usage_total={"total_tokens": 100},
    )
    rid = save_analysis_run(record, stage1_mode="delta", db_path=db)
    assert rid
    latest = get_latest_analysis_run("XAUUSD", "15m", db_path=db)
    assert latest is not None
    assert latest["stage1_mode"] == "delta"
    assert latest["usage_json"]["total_tokens"] == 100


def test_compact_stage1_for_delta() -> None:
    big = {
        "cycle_position": "trending_tr",
        "direction": "bullish",
        "key_signals": ["a" * 400, "b", "c", "d", "e"],
        "htf_context": "x" * 2000,
        "extra": "dropped",
    }
    compact = compact_stage1_for_delta(big)
    assert "extra" not in compact
    assert len(compact["key_signals"]) <= 4
    assert len(compact["htf_context"]) <= 1201