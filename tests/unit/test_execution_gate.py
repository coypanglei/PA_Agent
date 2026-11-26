from pa_agent.mt5_bridge.execution_gate import GateContext, evaluate_execution_gate
from types import SimpleNamespace


def _settings(**kw: object) -> SimpleNamespace:
    base = {
        "gate_crossed_limit_action": "skip",
        "gate_max_entry_deviation_atr": 2.0,
        "gate_check_rr": True,
        "gate_check_trader_equation": True,
    }
    base.update(kw)
    return SimpleNamespace(**base)


def _risk(min_rr: float = 1.2) -> SimpleNamespace:
    return SimpleNamespace(min_rr=min_rr, max_tp1_rr=None, effective_max_tp1_rr=min_rr)


def test_gate_rejects_stop_penetrated_long() -> None:
    dec = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 100.0,
        "stop_loss_price": 95.0,
        "take_profit_price": 110.0,
        "estimated_win_rate": 55,
    }
    ctx = GateContext(bid=99.0, ask=99.2, k1_high=101, k1_low=94.0, k1_close=98, atr=2.0, tick=0.01)
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk())
    assert not r.allowed
    assert "stop" in r.message


def test_gate_skip_crossed_sell_limit() -> None:
    dec = {
        "order_type": "限价单",
        "order_direction": "做空",
        "entry_price": 100.0,
        "stop_loss_price": 105.0,
        "take_profit_price": 90.0,
        "estimated_win_rate": 55,
    }
    ctx = GateContext(bid=100.5, ask=100.8, k1_high=101.0, k1_low=98, k1_close=100.2, atr=2.0, tick=0.01)
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk(1.0))
    assert not r.allowed
    assert "crossed" in r.message


def test_gate_allows_resting_buy_limit_k1_wick_below_entry() -> None:
    """Buy limit below ask: K1 low through entry still allows pending."""
    dec = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 4164.0,
        "stop_loss_price": 4158.0,
        "take_profit_price": 4176.0,
        "estimated_win_rate": 50,
    }
    ctx = GateContext(
        bid=4164.68,
        ask=4165.01,
        k1_high=4162.97,
        k1_low=4160.63,
        k1_close=4161.37,
        atr=8.67,
        tick=0.01,
    )
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk())
    assert r.allowed, r.message


def test_gate_allows_resting_buy_limit_far_below_ask() -> None:
    """Buy limit still under the ask is a pullback, even when distance exceeds 2 ATR."""
    dec = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 4100.0,
        "stop_loss_price": 4090.0,
        "take_profit_price": 4120.0,
        "estimated_win_rate": 55,
    }
    ctx = GateContext(
        bid=4164.6,
        ask=4165.0,
        k1_high=4168.0,
        k1_low=4155.0,
        k1_close=4162.0,
        atr=8.0,
        tick=0.01,
    )
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk())
    assert r.allowed, r.message


def test_gate_allows_resting_sell_k1_wick_above_entry_not_through_stop() -> None:
    """K1 can tag entry; stop above K1 high — pending short limit still valid."""
    dec = {
        "order_type": "限价单",
        "order_direction": "做空",
        "entry_price": 4163.21,
        "stop_loss_price": 4167.16,
        "take_profit_price": 4155.5,
        "estimated_win_rate": 45,
    }
    ctx = GateContext(
        bid=4151.03,
        ask=4151.36,
        k1_high=4163.48,
        k1_low=4158.93,
        k1_close=4160.09,
        atr=6.84,
        tick=0.01,
    )
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk(1.4))
    assert r.allowed, r.message


def test_gate_allows_resting_sell_when_k1_wick_tags_entry() -> None:
    """14:10 short: K1 high tagged 4163.21 while bid was still 4151."""
    dec = {
        "order_type": "限价单",
        "order_direction": "做空",
        "entry_price": 4163.21,
        "stop_loss_price": 4167.16,
        "take_profit_price": 4155.5,
        "estimated_win_rate": 45,
    }
    ctx = GateContext(
        bid=4151.03,
        ask=4151.36,
        k1_high=4163.48,
        k1_low=4158.93,
        k1_close=4160.09,
        atr=6.84,
        tick=0.01,
    )
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk(1.4))
    assert r.allowed, r.message


def test_gate_allows_resting_sell_limit_above_bid() -> None:
    """Pullback short limit above current bid (wide dev) must not be blocked as stale."""
    dec = {
        "order_type": "限价单",
        "order_direction": "做空",
        "entry_price": 4172.0,
        "stop_loss_price": 4178.0,
        "take_profit_price": 4159.0,
        "estimated_win_rate": 55,
    }
    ctx = GateContext(
        bid=4156.0,
        ask=4156.3,
        k1_high=4162.0,
        k1_low=4150.0,
        k1_close=4155.0,
        atr=5.68,
        tick=0.01,
    )
    r = evaluate_execution_gate(dec, ctx, mt5_settings=_settings(), risk_settings=_risk())
    assert r.allowed, r.message


def test_gate_limit_to_market_when_configured() -> None:
    dec = {
        "order_type": "限价单",
        "order_direction": "做空",
        "entry_price": 100.0,
        "stop_loss_price": 105.0,
        "take_profit_price": 88.0,
        "estimated_win_rate": 60,
    }
    ctx = GateContext(bid=100.5, ask=100.8, k1_high=101.0, k1_low=98, k1_close=100.2, atr=2.0, tick=0.01)
    r = evaluate_execution_gate(
        dec,
        ctx,
        mt5_settings=_settings(gate_crossed_limit_action="market"),
        risk_settings=_risk(1.0),
    )
    assert r.allowed
    assert r.decision["order_type"] == "市价单"
