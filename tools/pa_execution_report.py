"""PA → MT5 execution audit report (JSONL + sidecars).

Examples::

    python tools/pa_execution_report.py
    python tools/pa_execution_report.py --days 14 --save
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.mt5_bridge.execution_report import build_report_markdown, write_report_file  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="PA MT5 execution audit summary")
    p.add_argument("--days", type=float, default=7.0, help="Report window in days (UTC)")
    p.add_argument(
        "--save",
        action="store_true",
        help="Also write logs/reports/mt5_execution_report_*.md",
    )
    args = p.parse_args()
    md = build_report_markdown(days=args.days)
    print(md)
    if args.save:
        path = write_report_file(days=args.days)
        print(f"\nSaved: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
