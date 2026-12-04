from pa_agent.mt5_bridge.plans_store import OpenTradePlan
from pa_agent.mt5_bridge.position_manager import tp1_reached


def test_tp1_reached_long() -> None:
    plan = OpenTradePlan(
        plan_id="t",
        symbol="XAUUSD",
        is_buy=True,
        entry=100.0,
        stop=95.0,
        tp1=110.0,
        tp2=120.0,
        magic=1,
    )
    assert tp1_reached(plan, bid=110.0, ask=110.1)
    assert not tp1_reached(plan, bid=109.0, ask=109.2)


def test_tp1_reached_short() -> None:
    plan = OpenTradePlan(
        plan_id="t",
        symbol="XAUUSD",
        is_buy=False,
        entry=100.0,
        stop=105.0,
        tp1=90.0,
        tp2=80.0,
        magic=1,
    )
    assert tp1_reached(plan, bid=89.9, ask=90.0)
    assert not tp1_reached(plan, bid=91.0, ask=91.2)


def test_tp1_reached_short_rejects_tp1_above_entry() -> None:
    """Stale plans with TP1 above short entry must not trigger partial close."""
    plan = OpenTradePlan(
        plan_id="stale",
        symbol="XAUUSD",
        is_buy=False,
        entry=3605.29,
        stop=3613.5,
        tp1=3636.46,
        tp2=3600.0,
        magic=1,
    )
    assert not tp1_reached(plan, bid=3605.0, ask=3605.29)


def test_tp1_reached_long_rejects_tp1_below_entry() -> None:
    plan = OpenTradePlan(
        plan_id="stale-long",
        symbol="XAUUSD",
        is_buy=True,
        entry=100.0,
        stop=95.0,
        tp1=90.0,
        tp2=120.0,
        magic=1,
    )
    assert not tp1_reached(plan, bid=100.0, ask=100.1)
