"""Print post-TP1 trail math for open plan (one MT5 session)."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_agent.config.paths import SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.mt5_bridge.plans_store import load_plan  # noqa: E402
from pa_agent.mt5_bridge.post_tp1_protection import (  # noqa: E402
    post_tp1_floor_sl,
    post_tp1_settings,
    propose_post_tp1_sl,
)
from pa_agent.mt5_bridge.position_manager import (  # noqa: E402
    _atr_from_rates,
    _proposed_trail_sl,
    _resolve_trail_atr_mult,
)
from pa_agent.mt5_bridge.pre_tp1_protection import update_mfe_mark  # noqa: E402
from pa_agent.mt5_bridge.session import Mt5Session  # noqa: E402


def main() -> int:
    plan_id = "2026-11-30_13-11-20_XAUUSD_15m"
    plan = load_plan(plan_id)
    if plan is None:
        print("no plan")
        return 1
    settings = load_settings(SETTINGS_JSON_PATH).mt5_execution
    cfg = settings
    sess = Mt5Session(terminal_path=cfg.terminal_path)
    sess.connect()
    try:
        import MetaTrader5 as mt5

        pos = mt5.positions_get(ticket=plan.ticket_a)
        pos = pos[0] if pos else None
        sym = mt5.symbol_info(plan.symbol)
        digits = int(sym.digits) if sym else 2
        rates = mt5.copy_rates_from_pos(plan.symbol, mt5.TIMEFRAME_M15, 0, 60)
        if rates is None:
            print("no rates")
            return 1
        bar_time = int(rates[1]["time"])
        bar_utc = datetime.fromtimestamp(bar_time, tz=timezone.utc).isoformat()
        last_bar = int(plan.last_trail_bar_time or 0)
        last_utc = datetime.fromtimestamp(last_bar, tz=timezone.utc).isoformat() if last_bar else "0"
        current_sl = float(pos.sl) if pos else 0.0
        tick = mt5.symbol_info_tick(plan.symbol)
        mfe = update_mfe_mark(
            is_buy=plan.is_buy,
            previous=plan.mfe_mark_price,
            bid=float(tick.bid) if tick else 0.0,
            ask=float(tick.ask) if tick else 0.0,
        )
        print(f"plan_id          : {plan.plan_id}")
        print(f"tp1_partial_done : {plan.tp1_partial_done}")
        print(f"ticket           : {plan.ticket_a}")
        print(f"pos volume/sl    : {float(pos.volume) if pos else '?'} / {current_sl}")
        print(f"bid/ask          : {tick.bid if tick else '?'} / {tick.ask if tick else '?'}")
        print(f"mfe_mark         : {mfe}")
        print(f"last_closed_bar  : {bar_time} ({bar_utc})")
        print(f"last_trail_bar   : {last_bar} ({last_utc})  new_bar={bar_time > last_bar}")
        if plan.tp1_partial_done:
            pc = post_tp1_settings(cfg)
            floor = post_tp1_floor_sl(
                is_buy=plan.is_buy,
                entry=plan.entry,
                stop=plan.stop,
                buffer=float(pc["buffer"]),
                min_lock_r=float(pc["min_lock_r"]),
            )
            proposed, detail = propose_post_tp1_sl(
                is_buy=plan.is_buy,
                rates=rates,
                mfe=mfe,
                current_sl=current_sl,
                floor_sl=floor,
                digits=digits,
                swing_bars=int(pc["swing_bars"]),
                atr_period=int(pc["atr_period"]),
                swing_atr_mult=float(pc["swing_atr_mult"]),
                mfe_atr_mult=float(pc["mfe_atr_mult"]),
            )
            print(f"mode             : post_tp1_v1 swing={pc['swing_bars']} "
                  f"swing_mult={pc['swing_atr_mult']} mfe_mult={pc['mfe_atr_mult']}")
            print(f"floor_sl         : {floor}")
            print(f"detail           : {detail}")
            print(f"proposed_sl      : {proposed}")
        else:
            buf = float(getattr(cfg, "trail_breakeven_buffer_price", 0) or 0)
            floor = plan.entry - buf if plan.breakeven_applied else plan.stop
            atr_mult, profit_r, tier_lo = _resolve_trail_atr_mult(plan, cfg)
            proposed = _proposed_trail_sl(
                is_buy=plan.is_buy,
                rates=rates,
                swing_bars=int(getattr(cfg, "trail_swing_bars", 5)),
                atr_period=int(getattr(cfg, "trail_atr_period", 14)),
                atr_mult=atr_mult,
                digits=digits,
                current_sl=current_sl,
                floor_sl=floor,
            )
            print(f"mode             : legacy pre-TP1 / tier")
            print(f"proposed_sl      : {proposed} profit_r={profit_r} atr_mult={atr_mult}")
    finally:
        sess.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())