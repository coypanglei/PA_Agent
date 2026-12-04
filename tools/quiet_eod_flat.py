"""Nightly flat before swap: cancel PA pending, close positions, prune open plans."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_agent.config.paths import SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.mt5_bridge.executor import _cancel_pending_orders  # noqa: E402
from pa_agent.mt5_bridge.ipc_lock import mt5_ipc_lock  # noqa: E402
from pa_agent.mt5_bridge.magic_registry import all_pa_magic_numbers  # noqa: E402
from pa_agent.mt5_bridge.plans_store import delete_plan, list_plans  # noqa: E402
from pa_agent.mt5_bridge.position_manager import _partial_close  # noqa: E402


def _close_position(position: Any, *, deviation: int) -> bool:
    vol = float(position.volume)
    if vol <= 0:
        return False
    return _partial_close(position, vol, deviation=deviation)


def main() -> int:
    parser = argparse.ArgumentParser(description="Flat PA MT5 exposure before quiet hours")
    parser.add_argument(
        "--profitable-only",
        action="store_true",
        help="Only close positions with floating profit>0 (losers stay — still pay swap at ~22:00)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print actions without sending orders",
    )
    args = parser.parse_args()

    settings = load_settings(SETTINGS_JSON_PATH)
    mt5_cfg = settings.mt5_execution
    symbol = str(getattr(mt5_cfg, "symbol", "XAUUSD") or "XAUUSD")
    term = getattr(mt5_cfg, "terminal_path", "") or ""
    deviation = int(getattr(mt5_cfg, "max_slippage_points", 30) or 30)
    magics = all_pa_magic_numbers(settings)

    import MetaTrader5 as mt5  # type: ignore[import]

    with mt5_ipc_lock(timeout_s=60):
        if not mt5.initialize(path=term or None):
            print("MT5 init failed", mt5.last_error())
            return 1
        try:
            cancelled = 0
            closed = 0
            skipped = 0
            for magic in magics:
                if args.dry_run:
                    pending = mt5.orders_get(symbol=symbol) or ()
                    cancelled += sum(1 for o in pending if int(o.magic) == magic)
                else:
                    cancelled += _cancel_pending_orders(symbol, magic)

                for p in mt5.positions_get(symbol=symbol) or ():
                    if int(p.magic) != int(magic):
                        continue
                    profit = float(getattr(p, "profit", 0.0) or 0.0)
                    if args.profitable_only and profit <= 0:
                        skipped += 1
                        print(f"skip ticket={p.ticket} profit={profit:+.2f} (profitable-only)")
                        continue
                    if args.dry_run:
                        print(f"would close ticket={p.ticket} vol={p.volume} profit={profit:+.2f} magic={magic}")
                        closed += 1
                        continue
                    if _close_position(p, deviation=deviation):
                        print(f"closed ticket={p.ticket} profit={profit:+.2f} magic={magic}")
                        closed += 1
                    else:
                        print(f"FAILED close ticket={p.ticket} magic={magic}", file=sys.stderr)
                        return 2

            for plan in list_plans():
                if plan.symbol and plan.symbol.strip() != symbol:
                    continue
                if int(plan.magic) not in magics:
                    continue
                if not args.dry_run:
                    delete_plan(plan.plan_id)
                print(f"{'would prune' if args.dry_run else 'pruned'} plan {plan.plan_id}")

            mode = "profitable-only" if args.profitable_only else "flat-all"
            print(
                f"quiet_eod_flat done mode={mode} cancelled_pending={cancelled} "
                f"closed={closed} skipped_losers={skipped} dry_run={args.dry_run}"
            )
            return 0
        finally:
            mt5.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())