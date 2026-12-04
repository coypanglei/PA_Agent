"""Send one PushPlus message through the engine notifier (used by the watchdog).

    python tools/eng_notify.py --test
    python tools/eng_notify.py --level P0 --title "引擎进程不在" --line "已自动重启"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.notify.pushplus import Message, Notifier  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", default="P0", choices=["P0", "P1", "P2"])
    ap.add_argument("--title", default="")
    ap.add_argument("--line", action="append", default=[])
    ap.add_argument("--test", action="store_true")
    args = ap.parse_args()
    notifier = Notifier(async_send=False)
    if not notifier.enabled:
        print("pushplus token not configured")
        return 2
    if args.test:
        msg = Message("P1", "测试推送", ["告警通道正常"])
    else:
        msg = Message(args.level, args.title or "通知", args.line)
    notifier.notify(msg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
