"""Run pa_engine live against the MT5 terminal (demo account).

    python tools/eng_live.py --params v001 --dry      # log orders, send nothing
    python tools/eng_live.py --params v001            # real orders (magic 2027xxxx)
    python tools/eng_live.py --params v001 --once     # one poll, then exit
"""
from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.config import load_params  # noqa: E402
from pa_engine.live.runner import LOG_DIR, LiveConfig, LiveRunner  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v001")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--poll", type=float, default=2.0)
    args = ap.parse_args()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handlers = [RotatingFileHandler(LOG_DIR / "live.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8"),
                logging.StreamHandler()]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    runner = LiveRunner(load_params(args.params), LiveConfig(poll_s=args.poll, dry=args.dry))
    runner.run(once=args.once)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
