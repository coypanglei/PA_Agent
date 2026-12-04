"""Map PA stage-2 decision dict → execution plan."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


TRADE_ORDER_TYPES = ("限价单", "突破单", "市价单")


def is_tradable_decision(decision: dict[str, Any] | None) -> bool:
    if not isinstance(decision, dict):
        return False
    return str(decision.get("order_type") or "").strip() in TRADE_ORDER_TYPES


def _is_long(text: str) -> bool | None:
    t = (text or "").strip()
    if "多" in t or t.lower() in ("long", "buy", "bull"):
        return True
    if "空" in t or t.lower() in ("short", "sell", "bear"):
        return False
    return None


@dataclass(frozen=True)
class ExecutionPlan:
    symbol: str
    order_type: str
    is_buy: bool
    entry: float
    stop: float
    take_profit: float
    take_profit_2: float | None = None
    decision_id: str = ""
    lane_id: str | None = None
    lane_label: str | None = None


def plan_from_decision(decision: dict[str, Any], *, default_symbol: str) -> ExecutionPlan | None:
    ot = str(decision.get("order_type") or "").strip()
    if ot in ("不下单", "no_order", "观望", ""):
        return None
    direction = str(decision.get("order_direction") or "")
    long = _is_long(direction)
    if long is None:
        return None
    try:
        entry = float(decision.get("entry_price"))
        stop = float(decision.get("stop_loss_price"))
        tp = float(decision.get("take_profit_price"))
    except (TypeError, ValueError):
        return None
    if entry <= 0 or stop <= 0 or tp <= 0:
        return None
    if ot not in ("限价单", "突破单", "市价单"):
        return None
    tp2_raw = decision.get("take_profit_price_2")
    tp2: float | None = None
    if tp2_raw is not None and tp2_raw != "":
        try:
            tp2 = float(tp2_raw)
            if tp2 <= 0:
                tp2 = None
        except (TypeError, ValueError):
            tp2 = None

    did = str(decision.get("decision_id") or decision.get("signal_id") or "")
    lane_id = str(decision.get("pa_lane") or "").strip() or None
    lane_label = str(decision.get("pa_lane_label") or "").strip() or None
    return ExecutionPlan(
        symbol=default_symbol,
        order_type=ot,
        is_buy=long,
        entry=entry,
        stop=stop,
        take_profit=tp,
        take_profit_2=tp2,
        decision_id=did,
        lane_id=lane_id,
        lane_label=lane_label,
    )
