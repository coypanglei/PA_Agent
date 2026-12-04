"""Account-level pre-trade guard (all PA lanes together).

The per-lane checks in ``executor`` only look at their own magic, so two lanes could each
risk 2% on the same idea. This guard looks at **every** PA magic:

* ``max_total_risk_percent``  - initial risk of all other PA positions/pendings + this entry
* ``max_daily_loss_percent``  - realized PnL of the broker day across all PA magics
* ``max_consecutive_losses``  - losing closes in a row today

``evaluate_risk_guard`` is pure; ``check_account_risk`` gathers the MT5 facts.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Iterable

from pa_agent.mt5_bridge.deal_history import (
    consecutive_losses,
    fetch_deals_since,
    realized_today,
    server_offset_seconds,
)

logger = logging.getLogger(__name__)


@dataclass
class GuardVerdict:
    allowed: bool
    message: str = ""
    reason_code: str = ""
    details: dict[str, Any] = field(default_factory=dict)


def money_per_price_unit_per_lot(symbol_info: Any) -> float | None:
    tick_size = float(getattr(symbol_info, "trade_tick_size", 0) or 0)
    tick_value = float(getattr(symbol_info, "trade_tick_value", 0) or 0)
    if tick_size <= 0 or tick_value <= 0:
        return None
    return tick_value / tick_size


def item_risk_money(
    *,
    is_buy: bool,
    open_price: float,
    sl: float,
    volume: float,
    per_unit: float,
) -> float:
    """Money lost if ``sl`` is hit from ``open_price``; 0 when sl is unset or already in profit."""
    if not sl or sl <= 0 or volume <= 0:
        return 0.0
    dist = (open_price - sl) if is_buy else (sl - open_price)
    return max(0.0, dist) * volume * per_unit


def evaluate_risk_guard(
    *,
    equity: float,
    new_risk_money: float,
    other_open_risk_money: float,
    daily_pnl: float,
    closed_pnls_today: list[float],
    max_total_risk_percent: float,
    max_daily_loss_percent: float,
    max_consecutive_losses: int,
) -> GuardVerdict:
    details = {
        "equity": round(equity, 2),
        "new_risk_money": round(new_risk_money, 2),
        "other_open_risk_money": round(other_open_risk_money, 2),
        "daily_pnl": round(daily_pnl, 2),
        "consecutive_losses": consecutive_losses(closed_pnls_today),
    }
    if equity <= 0:
        return GuardVerdict(True, "", "", details)

    if max_daily_loss_percent > 0:
        limit = -equity * max_daily_loss_percent / 100.0
        if daily_pnl <= limit:
            return GuardVerdict(
                False,
                f"risk_guard: daily loss {daily_pnl:.2f} <= limit {limit:.2f} "
                f"({max_daily_loss_percent:g}% of equity) - no new entries today",
                "risk_daily_loss_limit",
                details,
            )
    if max_consecutive_losses > 0 and details["consecutive_losses"] >= max_consecutive_losses:
        return GuardVerdict(
            False,
            f"risk_guard: {details['consecutive_losses']} consecutive losing closes today "
            f"(limit {max_consecutive_losses})",
            "risk_consecutive_losses",
            details,
        )
    if max_total_risk_percent > 0:
        total_pct = (other_open_risk_money + new_risk_money) / equity * 100.0
        details["total_risk_percent_after"] = round(total_pct, 3)
        if total_pct > max_total_risk_percent + 1e-9:
            return GuardVerdict(
                False,
                f"risk_guard: total PA risk would be {total_pct:.2f}% of equity "
                f"(other open {other_open_risk_money:.2f} + new {new_risk_money:.2f}); "
                f"limit {max_total_risk_percent:g}%",
                "risk_total_exposure_limit",
                details,
            )
    return GuardVerdict(True, "", "", details)


def other_open_risk_money(
    *,
    symbol_info: Any,
    magics: Iterable[int],
    exclude_magic: int,
) -> float:
    """Initial risk of every PA position and pending order except those of ``exclude_magic``."""
    import MetaTrader5 as mt5  # type: ignore[import]

    per_unit = money_per_price_unit_per_lot(symbol_info)
    if per_unit is None:
        return 0.0
    wanted = {int(m) for m in magics} - {int(exclude_magic)}
    total = 0.0
    for p in mt5.positions_get() or ():
        if int(p.magic) not in wanted:
            continue
        total += item_risk_money(
            is_buy=int(p.type) == int(mt5.POSITION_TYPE_BUY),
            open_price=float(p.price_open),
            sl=float(p.sl or 0),
            volume=float(p.volume),
            per_unit=per_unit,
        )
    buy_types = {int(mt5.ORDER_TYPE_BUY_LIMIT), int(mt5.ORDER_TYPE_BUY_STOP)}
    for o in mt5.orders_get() or ():
        if int(o.magic) not in wanted:
            continue
        total += item_risk_money(
            is_buy=int(o.type) in buy_types,
            open_price=float(o.price_open),
            sl=float(o.sl or 0),
            volume=float(o.volume_current),
            per_unit=per_unit,
        )
    return total


def check_account_risk(
    *,
    settings: Any,
    magics: list[int],
    this_magic: int,
    symbol: str,
    symbol_info: Any,
    equity: float,
    new_volume: float,
    entry: float,
    stop: float,
) -> GuardVerdict:
    """Gather MT5 facts and evaluate. Fails OPEN on data errors (logged), never blocks on them."""
    if not bool(getattr(settings, "risk_guard_enabled", True)):
        return GuardVerdict(True, "", "", {"disabled": True})
    max_total = float(getattr(settings, "max_total_risk_percent", 0) or 0)
    max_daily = float(getattr(settings, "max_daily_loss_percent", 0) or 0)
    max_consec = int(getattr(settings, "max_consecutive_losses", 0) or 0)
    if max_total <= 0 and max_daily <= 0 and max_consec <= 0:
        return GuardVerdict(True, "", "", {"disabled": True})

    per_unit = money_per_price_unit_per_lot(symbol_info)
    new_risk = (
        abs(float(entry) - float(stop)) * float(new_volume) * per_unit if per_unit else 0.0
    )
    try:
        other = (
            other_open_risk_money(symbol_info=symbol_info, magics=magics, exclude_magic=this_magic)
            if max_total > 0
            else 0.0
        )
        daily_pnl, closed = 0.0, []
        if max_daily > 0 or max_consec > 0:
            import MetaTrader5 as mt5  # type: ignore[import]

            offset = server_offset_seconds(symbol)
            tick = mt5.symbol_info_tick(symbol)
            server_now = int(getattr(tick, "time", 0) or 0)
            if server_now <= 0:
                raise RuntimeError("no tick time for broker day start")
            day_start = server_now - (server_now % 86400)  # server-scale midnight
            deals = fetch_deals_since(day_start, offset)
            daily_pnl, closed = realized_today(
                deals, magics=magics, server_day_start_ts=day_start
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("risk_guard data error (fail-open): %s", exc)
        return GuardVerdict(True, "", "risk_guard_data_error", {"error": str(exc)})

    return evaluate_risk_guard(
        equity=equity,
        new_risk_money=new_risk,
        other_open_risk_money=other,
        daily_pnl=daily_pnl,
        closed_pnls_today=closed,
        max_total_risk_percent=max_total,
        max_daily_loss_percent=max_daily,
        max_consecutive_losses=max_consec,
    )
