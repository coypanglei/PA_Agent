"""PostgreSQL audit DB: init schema and optional JSONL backfill."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.mt5_bridge.execution_store import (  # noqa: E402
    audit_dsn,
    backfill_jsonl,
    backfill_open_plans,
    ensure_schema,
    recent_events,
)


def main() -> int:
    p = argparse.ArgumentParser(description="PA execution audit (PostgreSQL)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Show DSN (masked) and table readiness")
    sub.add_parser("init", help="Create tables if missing")
    bf = sub.add_parser("backfill", help="Import logs/mt5_execution.jsonl")
    bf.add_argument("--path", type=Path, default=None)
    sub.add_parser("backfill-plans", help="Snapshot records/mt5_open_plans/*.json")
    q = sub.add_parser("recent", help="Print recent events")
    q.add_argument("--plan-id", default="")
    q.add_argument("--limit", type=int, default=20)
    args = p.parse_args()

    dsn = audit_dsn()
    if not dsn:
        print("audit: disabled (audit_db_enabled=false or empty DSN)")
        return 1

    def _mask(url: str) -> str:
        if "@" not in url:
            return url
        prefix, rest = url.split("@", 1)
        if "://" in prefix:
            scheme, _cred = prefix.split("://", 1)
            return f"{scheme}://***@{rest}"
        return f"***@{rest}"

    if args.cmd == "status":
        print(f"dsn: {_mask(dsn)}")
        print(f"schema_ok: {ensure_schema()}")
        return 0
    if args.cmd == "init":
        ok = ensure_schema()
        print("ok" if ok else "failed")
        return 0 if ok else 1
    if args.cmd == "backfill":
        n = backfill_jsonl(args.path)
        print(f"imported {n} rows")
        return 0
    if args.cmd == "backfill-plans":
        n = backfill_open_plans()
        print(f"snapshotted {n} plans")
        return 0
    if args.cmd == "recent":
        rows = recent_events(plan_id=args.plan_id or None, limit=args.limit)
        for row in rows:
            print(row.get("ts"), row.get("event"), (row.get("message") or "")[:100])
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())