"""Session debug NDJSON (Cursor debug mode); not for production secrets."""
from __future__ import annotations

import json
import time
from typing import Any

from pa_agent.config.paths import PROJECT_ROOT

_SESSION = "9badcc"
# Workspace root (Cursor) or project logs fallback if nested path differs
_LOG = PROJECT_ROOT.parent.parent / "debug-9badcc.log"
_LOG_FALLBACK = PROJECT_ROOT / "logs" / "debug-9badcc.log"


def agent_debug_log(
    location: str,
    message: str,
    *,
    data: dict[str, Any] | None = None,
    hypothesis_id: str = "",
    run_id: str = "",
) -> None:
    payload: dict[str, Any] = {
        "sessionId": _SESSION,
        "timestamp": int(time.time() * 1000),
        "location": location,
        "message": message,
        "data": data or {},
        "hypothesisId": hypothesis_id,
    }
    if run_id:
        payload["runId"] = run_id
    line = json.dumps(payload, ensure_ascii=False) + "\n"
    for path in (_LOG, _LOG_FALLBACK):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
            return
        except OSError:
            continue
