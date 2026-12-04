"""Print TMGM/MT5 server skew and recent swap deal timestamps (local clock)."""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_agent.config.paths import SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.mt5_bridge.ipc_lock import mt5_ipc_lock  # noqa: E402


def main() -> None:
    settings = load_settings(SETTINGS_JSON_PATH)
    sym = settings.mt5_execution.symbol
    term = settings.mt5_execution.terminal_path or ""
    import MetaTrader5 as mt5  # type: ignore[import]

    with mt5_ipc_lock(timeout_s=45):
        if not mt5.initialize(path=term or None):
            print("MT5 init failed", mt5.last_error())
            return
        try:
            si = mt5.symbol_info(sym)
            if si:
                print(f"{si.name} swap_long={si.swap_long} swap_short={si.swap_short}")
            tick = mt5.symbol_info_tick(sym)
            local_t = int(time.time())
            server_t = int(tick.time) if tick else local_t
            offset_h = (server_t - local_t) / 3600.0
            local_tz = datetime.now().astimezone().tzinfo
            print(f"server_minus_local_hours={offset_h:+.2f}")
            rollover_local = (24 - offset_h) % 24
            print(
                "If rollover is at server 00:00, approximate Beijing rollover hour "
                f"≈ {rollover_local:.0f}:00 (22:00 when offset=+2)."
            )
            start = datetime.now().astimezone() - timedelta(days=14)
            deals = mt5.history_deals_get(start, datetime.now().astimezone())
            if deals:
                for d in deals:
                    if float(d.swap) == 0.0:
                        continue
                    t = datetime.fromtimestamp(int(d.time)).astimezone(local_tz)
                    print(f"swap_booked {t:%Y-%m-%d %H:%M} amount={float(d.swap):+.2f} magic={d.magic}")
        finally:
            mt5.shutdown()


if __name__ == "__main__":
    main()