"""MT5 CSV replay with 5m exec; no LLM."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.desk import run_replay  # noqa: E402
from pa_agent.config.paths import PROJECT_ROOT  # noqa: E402


def main() -> int:
    out_name = "report-replay-minstop.json"
    if len(sys.argv) > 1:
        out_name = sys.argv[1]
    report = run_replay()
    path = PROJECT_ROOT / "backtests" / out_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SUMMARY", json.dumps(report.get("summary"), ensure_ascii=False))
    cancelled = sum(
        1 for t in report.get("trades") or [] if "止损过窄已拒" in (t.get("note") or "")
    )
    print(f"CANCELLED_TIGHT_STOP={cancelled}")
    print(f"WROTE {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())