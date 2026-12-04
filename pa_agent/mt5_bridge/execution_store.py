"""PostgreSQL audit store: execution events, plan snapshots, ops log."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from pa_agent.config.paths import MT5_EXECUTION_LOG_PATH, SETTINGS_JSON_PATH

logger = logging.getLogger(__name__)

_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS pa_execution_events (
        id BIGSERIAL PRIMARY KEY,
        ts TIMESTAMPTZ NOT NULL,
        event TEXT,
        record_id TEXT,
        plan_id TEXT,
        symbol TEXT,
        ok BOOLEAN,
        reason_code TEXT,
        message TEXT,
        payload JSONB NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pa_exec_ts ON pa_execution_events (ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_pa_exec_plan ON pa_execution_events (plan_id)",
    "CREATE INDEX IF NOT EXISTS idx_pa_exec_event ON pa_execution_events (event)",
    """
    CREATE TABLE IF NOT EXISTS pa_plan_snapshots (
        id BIGSERIAL PRIMARY KEY,
        ts TIMESTAMPTZ NOT NULL,
        plan_id TEXT NOT NULL,
        source TEXT NOT NULL,
        ticket_a BIGINT,
        tp1 DOUBLE PRECISION,
        tp1_partial_done BOOLEAN NOT NULL DEFAULT FALSE,
        payload JSONB NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pa_snap_plan ON pa_plan_snapshots (plan_id)",
    "CREATE INDEX IF NOT EXISTS idx_pa_snap_ts ON pa_plan_snapshots (ts DESC)",
    """
    CREATE TABLE IF NOT EXISTS pa_ops_log (
        id BIGSERIAL PRIMARY KEY,
        ts TIMESTAMPTZ NOT NULL,
        category TEXT NOT NULL,
        action TEXT NOT NULL,
        plan_id TEXT,
        actor TEXT,
        detail JSONB NOT NULL DEFAULT '{}'::jsonb
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pa_ops_ts ON pa_ops_log (ts DESC)",
    "CREATE INDEX IF NOT EXISTS idx_pa_ops_plan ON pa_ops_log (plan_id)",
)

_schema_ready = False


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _load_mt5_settings():
    from pa_agent.config.settings import load_settings

    return load_settings(SETTINGS_JSON_PATH).mt5_execution


def audit_dsn() -> str | None:
    """Connection string from PA_AUDIT_POSTGRES_DSN or settings."""
    env = (os.environ.get("PA_AUDIT_POSTGRES_DSN") or "").strip()
    if env:
        return env
    try:
        cfg = _load_mt5_settings()
    except Exception:
        return None
    if not getattr(cfg, "audit_db_enabled", False):
        return None
    dsn = (getattr(cfg, "audit_postgres_dsn", None) or "").strip()
    return dsn or None


def _connect():
    import psycopg

    dsn = audit_dsn()
    if not dsn:
        return None
    return psycopg.connect(dsn, connect_timeout=8)


def ensure_schema() -> bool:
    global _schema_ready
    if _schema_ready:
        return True
    conn = _connect()
    if conn is None:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                for stmt in _SCHEMA_STATEMENTS:
                    cur.execute(stmt)
        _schema_ready = True
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_store schema failed: %s", exc)
        return False
    finally:
        conn.close()


def insert_execution_event(row: dict[str, Any]) -> None:
    if not ensure_schema():
        return
    payload = dict(row)
    ts_raw = payload.get("ts")
    if isinstance(ts_raw, str):
        try:
            ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        except ValueError:
            ts = _utc_now()
    else:
        ts = _utc_now()
    ok_val = payload.get("ok")
    if ok_val is None:
        ok_db = None
    else:
        ok_db = bool(ok_val)
    conn = _connect()
    if conn is None:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO pa_execution_events
                    (ts, event, record_id, plan_id, symbol, ok, reason_code, message, payload)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        ts,
                        payload.get("event"),
                        payload.get("record_id"),
                        payload.get("plan_id") or payload.get("record_id"),
                        payload.get("symbol"),
                        ok_db,
                        payload.get("reason_code"),
                        payload.get("message"),
                        json.dumps(payload, ensure_ascii=False),
                    ),
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_store insert_event failed: %s", exc)
    finally:
        conn.close()


def insert_plan_snapshot(plan: dict[str, Any], *, source: str) -> None:
    if not ensure_schema():
        return
    plan_id = str(plan.get("plan_id") or "")
    if not plan_id:
        return
    ticket = plan.get("ticket_a")
    conn = _connect()
    if conn is None:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO pa_plan_snapshots
                    (ts, plan_id, source, ticket_a, tp1, tp1_partial_done, payload)
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        _utc_now(),
                        plan_id,
                        source,
                        int(ticket) if ticket is not None else None,
                        float(plan["tp1"]) if plan.get("tp1") is not None else None,
                        bool(plan.get("tp1_partial_done")),
                        json.dumps(plan, ensure_ascii=False),
                    ),
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_store plan_snapshot failed: %s", exc)
    finally:
        conn.close()


def log_operation(
    *,
    category: str,
    action: str,
    detail: dict[str, Any] | None = None,
    plan_id: str | None = None,
    actor: str = "system",
) -> None:
    if not ensure_schema():
        return
    conn = _connect()
    if conn is None:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO pa_ops_log (ts, category, action, plan_id, actor, detail)
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        _utc_now(),
                        category,
                        action,
                        plan_id,
                        actor,
                        json.dumps(detail or {}, ensure_ascii=False),
                    ),
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_store ops_log failed: %s", exc)
    finally:
        conn.close()


def recent_events(*, plan_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    if not ensure_schema():
        return []
    conn = _connect()
    if conn is None:
        return []
    try:
        with conn:
            with conn.cursor() as cur:
                if plan_id:
                    cur.execute(
                        """
                        SELECT payload FROM pa_execution_events
                        WHERE plan_id = %s OR record_id = %s
                        ORDER BY id DESC LIMIT %s
                        """,
                        (plan_id, plan_id, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT payload FROM pa_execution_events
                        ORDER BY id DESC LIMIT %s
                        """,
                        (limit,),
                    )
                rows = cur.fetchall()
    except Exception as exc:  # noqa: BLE001
        logger.warning("execution_store recent_events failed: %s", exc)
        return []
    finally:
        conn.close()
    out: list[dict[str, Any]] = []
    for (payload,) in rows:
        if isinstance(payload, dict):
            out.append(payload)
        elif isinstance(payload, str):
            try:
                out.append(json.loads(payload))
            except json.JSONDecodeError:
                continue
    return out


def backfill_open_plans() -> int:
    """Snapshot current records/mt5_open_plans/*.json into pa_plan_snapshots."""
    from pa_agent.mt5_bridge.plans_store import list_plans

    n = 0
    for plan in list_plans():
        insert_plan_snapshot(plan.to_dict(), source="backfill")
        n += 1
    return n


def backfill_jsonl(path: Any | None = None) -> int:
    """Import existing mt5_execution.jsonl into Postgres (idempotent append)."""
    from pathlib import Path

    src = Path(path) if path else MT5_EXECUTION_LOG_PATH
    if not src.is_file():
        return 0
    n = 0
    for line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        insert_execution_event(row)
        n += 1
    return n