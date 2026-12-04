"""Open the local backtest desk (replay first, model tests from the page)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.desk import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
