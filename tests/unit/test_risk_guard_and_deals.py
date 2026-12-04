from __future__ import annotations

from types import SimpleNamespace

from pa_agent.mt5_bridge.deal_history import (
    DEAL_ENTRY_IN,
    DEAL_ENTRY_OUT,
    consecutive_losses,
    realized_today,
    summarize_deals,
)
from pa_agent.mt5_bridge.risk_guard import evaluate_risk_guard, item_risk_money

MAGIC = 20260412


def deal(*, entry, price, volume=0.1, profit=0.0, commission=0.0, swap=0.0, t=1000, pid=1, typ=0, reason=0, magic=MAGIC):
    return SimpleNamespace(
        entry=entry, price=price, volume=volume, profit=profit, commission=commission,
        swap=swap, fee=0.0, time=t, position_id=pid, type=typ, reason=reason, magic=magic, symbol="XAUUSD",
    )


def base(**kw):
    args = dict(
        equity=10_000.0, new_risk_money=200.0, other_open_risk_money=0.0, daily_pnl=0.0,
        closed_pnls_today=[], max_total_risk_percent=3.0, max_daily_loss_percent=6.0,
        max_consecutive_losses=0,
    )
    args.update(kw)
    return evaluate_risk_guard(**args)


def test_second_lane_same_idea_is_rejected():
    # first lane already risks 2% (200); second would add another 2% -> 4% > 3%
    v = base(other_open_risk_money=200.0)
    assert not v.allowed and v.reason_code == "risk_total_exposure_limit"


def test_first_entry_and_locked_profit_other_position_allowed():
    assert base().allowed
    # other position's stop is past entry -> its risk is 0
    assert item_risk_money(is_buy=True, open_price=100.0, sl=101.0, volume=1, per_unit=100) == 0.0
    assert base(other_open_risk_money=0.0).allowed


def test_daily_loss_limit_blocks():
    v = base(daily_pnl=-650.0)
    assert not v.allowed and v.reason_code == "risk_daily_loss_limit"
    assert base(daily_pnl=-500.0).allowed


def test_limits_off_when_zero():
    v = base(other_open_risk_money=10_000, daily_pnl=-9_999, max_total_risk_percent=0, max_daily_loss_percent=0)
    assert v.allowed


def test_consecutive_losses():
    assert consecutive_losses([5, -1, -2, -3]) == 3
    assert consecutive_losses([-1, 2]) == 0
    v = base(closed_pnls_today=[3, -1, -1], max_consecutive_losses=2)
    assert not v.allowed and v.reason_code == "risk_consecutive_losses"


def test_buy_risk_money():
    assert item_risk_money(is_buy=True, open_price=3700, sl=3690, volume=0.1, per_unit=100) == 100.0
    assert item_risk_money(is_buy=False, open_price=3700, sl=3710, volume=0.1, per_unit=100) == 100.0
    assert item_risk_money(is_buy=True, open_price=3700, sl=0, volume=0.1, per_unit=100) == 0.0


def test_summarize_never_filled():
    s = summarize_deals([], magic=MAGIC, symbol="XAUUSD", is_buy=False, entry=3735, stop=3741)
    assert s["status"] == "never_filled" and s["filled"] is False


def test_summarize_stopped_out_short():
    deals = [
        deal(entry=DEAL_ENTRY_IN, price=3735.0, commission=-0.5, typ=1, t=1000),
        deal(entry=DEAL_ENTRY_OUT, price=3741.0, profit=-60.0, commission=-0.5, typ=0, reason=4, t=2000),
    ]
    s = summarize_deals(deals, magic=MAGIC, symbol="XAUUSD", is_buy=False, entry=3735.0, stop=3741.0)
    assert s["status"] == "closed"
    assert s["net"] == -61.0
    assert s["r_multiple_avg_exit"] == -1.0
    assert s["final_exit_reason"] == "sl"


def test_summarize_partial_then_trail_long():
    deals = [
        deal(entry=DEAL_ENTRY_IN, price=3700.0, volume=0.10, typ=0, t=1000),
        deal(entry=DEAL_ENTRY_OUT, price=3710.0, volume=0.05, profit=50.0, typ=1, reason=3, t=1500),
        deal(entry=DEAL_ENTRY_OUT, price=3705.0, volume=0.05, profit=25.0, typ=1, reason=4, t=2000),
    ]
    s = summarize_deals(deals, magic=MAGIC, symbol="XAUUSD", is_buy=True, entry=3700.0, stop=3690.0)
    assert s["status"] == "closed" and s["net"] == 75.0
    assert s["exit_price"] == 3707.5 and s["r_multiple_avg_exit"] == 0.75


def test_other_magic_ignored_and_realized_today_groups_by_position():
    deals = [
        deal(entry=DEAL_ENTRY_IN, price=1, commission=-1, pid=1, t=100),
        deal(entry=DEAL_ENTRY_OUT, price=1, profit=-50, pid=1, t=200),
        deal(entry=DEAL_ENTRY_IN, price=1, commission=-1, pid=2, t=300),
        deal(entry=DEAL_ENTRY_OUT, price=1, profit=30, pid=2, t=400),
        deal(entry=DEAL_ENTRY_OUT, price=1, profit=-999, pid=3, t=500, magic=1),  # not ours
        deal(entry=DEAL_ENTRY_OUT, price=1, profit=-999, pid=4, t=10),  # before today
    ]
    total, closed = realized_today(deals, magics=[MAGIC], server_day_start_ts=50)
    assert total == -22.0 and closed == [-51.0, 29.0]


def test_min_lot_overshoot_rejected_only_when_cap_set():
    from pa_agent.mt5_bridge.executor import _risk_overshoot_message

    info = SimpleNamespace(trade_tick_size=0.01, trade_tick_value=1.0)  # $100 per 1.00 per lot
    # equity 2600, target 2% = $52. Stop 15.33 wide at min lot 0.03 -> $45.99 (fine);
    # at 0.10 lots -> $153 = 5.9% (way over 2% x 1.5)
    ok = _risk_overshoot_message(SimpleNamespace(max_risk_overshoot_ratio=1.5), sym_info=info,
                                 entry=3649.43, stop=3634.10, volume=0.03, equity=2600, risk_pct=2.0)
    assert ok is None
    bad = _risk_overshoot_message(SimpleNamespace(max_risk_overshoot_ratio=1.5), sym_info=info,
                                  entry=3649.43, stop=3634.10, volume=0.10, equity=2600, risk_pct=2.0)
    assert bad and "skipped" in bad
    off = _risk_overshoot_message(SimpleNamespace(max_risk_overshoot_ratio=0), sym_info=info,
                                  entry=3649.43, stop=3634.10, volume=0.10, equity=2600, risk_pct=2.0)
    assert off is None
