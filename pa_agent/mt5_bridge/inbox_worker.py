"""Process PA stage2 JSON files from records/mt5_inbox/."""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from pa_agent.config.paths import MT5_SIGNALS_INBOX_DIR, SETTINGS_JSON_PATH
from pa_agent.config.settings import load_settings
from pa_agent.mt5_bridge.decision import is_tradable_decision
from pa_agent.mt5_bridge.execution_audit import log_inbox_execution, log_inbox_skip_not_tradable
from pa_agent.mt5_bridge.executor import execute_decision
from pa_agent.mt5_bridge.session import Mt5Session

logger = logging.getLogger(__name__)

PROCESSED_DIR = MT5_SIGNALS_INBOX_DIR / "processed"
SKIPPED_DIR = MT5_SIGNALS_INBOX_DIR / "skipped"


def _archive(path: Path, dest_dir: Path) -> None:
    if not path.is_file():
        return
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / path.name
    if target.exists():
        target = dest_dir / f"{path.stem}_{int(path.stat().st_mtime_ns)}{path.suffix}"
    shutil.move(str(path), str(target))


def process_inbox_file(
    path: Path,
    *,
    settings: Any,
    session: Mt5Session | None = None,
) -> str:
    """Load one inbox JSON, execute if tradable, archive file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    decision = raw.get("decision") if isinstance(raw, dict) else None
    if not isinstance(decision, dict):
        decision = raw if isinstance(raw, dict) else {}
    record_id = str(raw.get("record_id") or path.stem)
    dec = dict(decision)
    dec.setdefault("decision_id", record_id)

    if not is_tradable_decision(dec):
        msg = f"{path.name}: skip (not tradable order_type={dec.get('order_type')!r})"
        log_inbox_skip_not_tradable(record_id, message=msg, decision=dec)
        _archive(path, SKIPPED_DIR)
        return msg

    root = load_settings(SETTINGS_JSON_PATH)
    res = execute_decision(
        dec,
        settings=settings,
        risk_settings=root.risk,
        session=session,
    )
    log_inbox_execution(
        record_id,
        symbol=str(getattr(settings, "symbol", "") or raw.get("symbol") or ""),
        inbox_payload=raw if isinstance(raw, dict) else None,
        result=res,
        audit=res.audit,
        dry_run=bool(res.dry_run),
    )
    _archive(path, PROCESSED_DIR if res.ok else SKIPPED_DIR)
    return f"{path.name}: {res.message}"


def poll_inbox(
    *,
    settings: Any,
    inbox_dir: Path | None = None,
    seen: set[str] | None = None,
    session: Mt5Session | None = None,
) -> list[str]:
    inbox = inbox_dir or MT5_SIGNALS_INBOX_DIR
    inbox.mkdir(parents=True, exist_ok=True)
    if seen is None:
        seen = set()
    messages: list[str] = []
    for path in sorted(inbox.glob("*.json")):
        key = f"{path.name}:{path.stat().st_mtime_ns}"
        if key in seen:
            continue
        seen.add(key)
        try:
            messages.append(process_inbox_file(path, settings=settings, session=session))
        except Exception as exc:  # noqa: BLE001
            logger.exception("inbox %s failed", path.name)
            messages.append(f"{path.name}: ERROR {exc}")
    return messages
