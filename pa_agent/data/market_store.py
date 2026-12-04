"""SQLite store: closed bars, geometry features, analysis runs (replay / delta prompts)."""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pa_agent.ai.kline_features import compute_kline_geometry_features
from pa_agent.config.paths import MARKET_DATA_DB_PATH
from pa_agent.data.base import KlineBar, KlineFrame, normalize_kline_bar
from pa_agent.records.pending_writer import record_basename
from pa_agent.records.schema import AnalysisRecord

logger = logging.getLogger(__name__)

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS pa_bars (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        ts_open_ms INTEGER NOT NULL,
        open REAL NOT NULL,
        high REAL NOT NULL,
        low REAL NOT NULL,
        close REAL NOT NULL,
        volume REAL NOT NULL DEFAULT 0,
        ema20 REAL,
        atr14 REAL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (symbol, timeframe, ts_open_ms)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pa_bar_features (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        ts_open_ms INTEGER NOT NULL,
        feature_rev INTEGER NOT NULL,
        payload_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (symbol, timeframe, ts_open_ms, feature_rev)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pa_analysis_runs (
        record_id TEXT PRIMARY KEY,
        parent_record_id TEXT,
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        anchor_ts_open_ms INTEGER NOT NULL,
        stage1_mode TEXT NOT NULL DEFAULT 'full',
        stage1_json TEXT,
        stage2_json TEXT,
        usage_json TEXT,
        program_market_state_json TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pa_bars_sym_tf ON pa_bars (symbol, timeframe, ts_open_ms DESC)",
    "CREATE INDEX IF NOT EXISTS idx_pa_runs_anchor ON pa_analysis_runs (symbol, timeframe, anchor_ts_open_ms DESC)",
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_db_path(settings: Any | None = None) -> Path:
    if settings is not None:
        md = getattr(settings, "market_data", None)
        if md is not None:
            custom = str(getattr(md, "sqlite_path", "") or "").strip()
            if custom:
                return Path(custom).expanduser().resolve()
    return MARKET_DATA_DB_PATH


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema(db_path: Path | None = None, *, settings: Any | None = None) -> Path:
    path = db_path or resolve_db_path(settings)
    with _connect(path) as conn:
        for stmt in _SCHEMA:
            conn.execute(stmt)
        conn.commit()
    return path


def _k1_ts_ms(frame: KlineFrame) -> int:
    if not frame.bars:
        return 0
    return int(frame.bars[0].ts_open)


def upsert_bars_from_frame(
    frame: KlineFrame,
    *,
    db_path: Path | None = None,
    settings: Any | None = None,
) -> int:
    """Insert or replace OHLC rows for all bars in *frame* (newest-first list)."""
    path = ensure_schema(db_path, settings=settings)
    sym = frame.symbol
    tf = frame.timeframe
    now = _utc_iso()
    rows: list[tuple[Any, ...]] = []
    for i, bar in enumerate(frame.bars):
        ema = (
            float(frame.indicators.ema20[i])
            if i < len(frame.indicators.ema20)
            else None
        )
        atr = (
            float(frame.indicators.atr14[i])
            if i < len(frame.indicators.atr14)
            else None
        )
        rows.append(
            (
                sym,
                tf,
                int(bar.ts_open),
                float(bar.open),
                float(bar.high),
                float(bar.low),
                float(bar.close),
                float(bar.volume),
                ema,
                atr,
                now,
            )
        )
    if not rows:
        return 0
    with _connect(path) as conn:
        conn.executemany(
            """
            INSERT INTO pa_bars (
                symbol, timeframe, ts_open_ms, open, high, low, close, volume,
                ema20, atr14, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, timeframe, ts_open_ms) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, volume=excluded.volume,
                ema20=excluded.ema20, atr14=excluded.atr14, updated_at=excluded.updated_at
            """,
            rows,
        )
        conn.commit()
    return len(rows)


def upsert_bar_features_from_frame(
    frame: KlineFrame,
    *,
    feature_rev: int = 1,
    db_path: Path | None = None,
    settings: Any | None = None,
) -> int:
    """Materialize geometry features per bar (full window compute, one row per ts)."""
    path = ensure_schema(db_path, settings=settings)
    if settings is not None:
        md = getattr(settings, "market_data", None)
        if md is not None:
            feature_rev = int(getattr(md, "feature_rev", feature_rev) or feature_rev)
    feats = compute_kline_geometry_features(frame)
    if not feats:
        return 0
    bar_by_ts = {int(b.ts_open): b for b in frame.bars}
    sym = frame.symbol
    tf = frame.timeframe
    now = _utc_iso()
    payload_rows: list[tuple[Any, ...]] = []
    for i, feat in enumerate(feats):
        if i >= len(frame.bars):
            break
        ts = int(frame.bars[i].ts_open)
        payload_rows.append(
            (
                sym,
                tf,
                ts,
                feature_rev,
                json.dumps(asdict(feat), ensure_ascii=False),
                now,
            )
        )
    with _connect(path) as conn:
        conn.executemany(
            """
            INSERT INTO pa_bar_features (
                symbol, timeframe, ts_open_ms, feature_rev, payload_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, timeframe, ts_open_ms, feature_rev) DO UPDATE SET
                payload_json=excluded.payload_json, updated_at=excluded.updated_at
            """,
            payload_rows,
        )
        conn.commit()
    _ = bar_by_ts
    return len(payload_rows)


def save_analysis_run(
    record: AnalysisRecord,
    *,
    parent_record_id: str | None = None,
    stage1_mode: str = "full",
    db_path: Path | None = None,
    settings: Any | None = None,
) -> str:
    path = ensure_schema(db_path, settings=settings)
    rid = record_basename(record)
    sym = record.meta.symbol
    tf = record.meta.timeframe
    anchor = _k1_ts_ms_from_record(record)
    stage1 = record.stage1_diagnosis
    stage2 = record.stage2_decision
    usage = record.usage_total or {}
    pms = getattr(record, "program_market_state", None)
    with _connect(path) as conn:
        conn.execute(
            """
            INSERT INTO pa_analysis_runs (
                record_id, parent_record_id, symbol, timeframe, anchor_ts_open_ms,
                stage1_mode, stage1_json, stage2_json, usage_json,
                program_market_state_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(record_id) DO UPDATE SET
                stage1_json=excluded.stage1_json,
                stage2_json=excluded.stage2_json,
                usage_json=excluded.usage_json,
                program_market_state_json=excluded.program_market_state_json
            """,
            (
                rid,
                parent_record_id,
                sym,
                tf,
                anchor,
                stage1_mode,
                json.dumps(stage1, ensure_ascii=False) if stage1 else None,
                json.dumps(stage2, ensure_ascii=False) if stage2 else None,
                json.dumps(usage, ensure_ascii=False),
                json.dumps(pms, ensure_ascii=False) if pms else None,
                _utc_iso(),
            ),
        )
        conn.commit()
    return rid


def _k1_ts_ms_from_record(record: AnalysisRecord) -> int:
    kline = record.kline_data or []
    if kline and isinstance(kline[0], dict):
        ts = kline[0].get("ts_open")
        if ts is not None:
            return int(ts)
    return 0


def get_latest_analysis_run(
    symbol: str,
    timeframe: str,
    *,
    db_path: Path | None = None,
    settings: Any | None = None,
) -> dict[str, Any] | None:
    path = ensure_schema(db_path, settings=settings)
    with _connect(path) as conn:
        row = conn.execute(
            """
            SELECT * FROM pa_analysis_runs
            WHERE symbol=? AND timeframe=?
            ORDER BY anchor_ts_open_ms DESC LIMIT 1
            """,
            (symbol, timeframe),
        ).fetchone()
    if row is None:
        return None
    out = dict(row)
    for key in ("stage1_json", "stage2_json", "usage_json", "program_market_state_json"):
        raw = out.get(key)
        if isinstance(raw, str) and raw:
            try:
                out[key] = json.loads(raw)
            except json.JSONDecodeError:
                pass
    return out


def bars_from_kline_data(rows: list[dict]) -> list[KlineBar]:
    """Rebuild KlineBar list from AnalysisRecord.kline_data (newest-first)."""
    out: list[KlineBar] = []
    for i, raw in enumerate(rows or []):
        if not isinstance(raw, dict):
            continue
        try:
            out.append(
                normalize_kline_bar(
                    KlineBar(
                        seq=int(raw.get("seq") or (i + 1)),
                        ts_open=float(raw["ts_open"]),
                        open=float(raw["open"]),
                        high=float(raw["high"]),
                        low=float(raw["low"]),
                        close=float(raw["close"]),
                        volume=float(raw.get("volume") or 0),
                        closed=bool(raw.get("closed", True)),
                    )
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def persist_analysis_cycle(
    record: AnalysisRecord,
    *,
    settings: Any | None,
    stage1_mode: str,
    parent_record_id: str | None = None,
) -> None:
    """Upsert bars/features and index the analysis run when market_data is enabled."""
    if settings is None:
        return
    md = getattr(settings, "market_data", None)
    if md is None or not getattr(md, "enabled", True):
        return
    if not getattr(md, "persist_on_analysis", True):
        return
    try:
        bars = bars_from_kline_data(record.kline_data) if record.kline_data else []
        if bars:
            from pa_agent.data.snapshot import compute_indicators

            indicators = compute_indicators(bars)
            frame = KlineFrame(
                symbol=record.meta.symbol,
                timeframe=record.meta.timeframe,
                bars=tuple(bars),
                indicators=indicators,
                snapshot_ts_local_ms=record.meta.timestamp_local_ms,
            )
            upsert_bars_from_frame(frame, settings=settings)
            upsert_bar_features_from_frame(frame, settings=settings)
        save_analysis_run(
            record,
            parent_record_id=parent_record_id,
            stage1_mode=stage1_mode,
            settings=settings,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("market_store persist skipped: %s", exc)


def compact_stage1_for_delta(stage1: dict[str, Any] | None) -> dict[str, Any]:
    """Shrink prior diagnosis for delta prompts (state memory, not chat replay)."""
    if not isinstance(stage1, dict) or not stage1:
        return {}
    keys = (
        "cycle_position",
        "alternative_cycle_position",
        "direction",
        "diagnosis_confidence",
        "gate_result",
        "support_levels",
        "resistance_levels",
        "risk_warning",
        "spike_stage",
        "climax_risk",
        "program_features",
        "incremental_delta",
    )
    out: dict[str, Any] = {k: stage1[k] for k in keys if k in stage1}
    signals = stage1.get("key_signals")
    if isinstance(signals, list):
        out["key_signals"] = [str(x)[:280] for x in signals[:4]]
    htf = stage1.get("htf_context")
    if isinstance(htf, str) and htf:
        out["htf_context"] = htf[:1200] + ("…" if len(htf) > 1200 else "")
    return out