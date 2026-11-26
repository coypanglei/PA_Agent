from pa_agent.mt5_bridge.trail_tiers import atr_multiplier_for_profit_r, profit_r_multiple


def test_profit_r_long() -> None:
    assert profit_r_multiple(is_buy=True, entry=100.0, stop=90.0, mark_price=110.0) == 1.0


def test_tier_looser_as_profit_grows() -> None:
    tiers = [
        {"min_profit_r": 0.0, "atr_multiplier": 1.5},
        {"min_profit_r": 1.0, "atr_multiplier": 2.5},
        {"min_profit_r": 2.0, "atr_multiplier": 4.0},
    ]
    m0, _ = atr_multiplier_for_profit_r(0.3, tiers, default_multiplier=9.0)
    m1, _ = atr_multiplier_for_profit_r(1.2, tiers, default_multiplier=9.0)
    m2, _ = atr_multiplier_for_profit_r(2.5, tiers, default_multiplier=9.0)
    assert m0 == 1.5
    assert m1 == 2.5
    assert m2 == 4.0
    assert m2 > m1 > m0
