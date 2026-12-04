from pa_agent.mt5_bridge.pre_tp1_protection import (
    is_near_tp1,
    progress_toward_tp1,
    protective_sl_cap,
    sl_price_for_locked_profit_r,
)


def test_progress_and_near_tp1_sell():
    entry, tp1, stop = 3665.8, 3646.43, 3678.1
    mfe = 3649.0
    assert progress_toward_tp1(is_buy=False, entry=entry, tp1=tp1, mark=mfe) > 0.85
    assert is_near_tp1(
        is_buy=False,
        entry=entry,
        tp1=tp1,
        mfe_mark=mfe,
        atr=9.0,
        progress_fraction=0.80,
        near_atr_multiplier=0.25,
    )


def test_lock_sl_sell():
    sl = sl_price_for_locked_profit_r(
        is_buy=False,
        entry=3665.8,
        stop=3678.1,
        lock_r=0.3,
    )
    assert sl < 3665.8
    assert abs(sl - (3665.8 - 0.3 * abs(3665.8 - 3678.1))) < 1e-6


def test_protective_sl_cap_tightens_at_one_r():
    cap_near = protective_sl_cap(
        is_buy=False,
        entry=3665.8,
        stop=3678.1,
        buffer=0.0,
        near_tp1=True,
        lock_profit_r=0.3,
        trail_min_profit_r=1.0,
        profit_r=1.2,
    )
    assert cap_near < 3678.1
    cap_idle = protective_sl_cap(
        is_buy=False,
        entry=3665.8,
        stop=3678.1,
        buffer=0.0,
        near_tp1=False,
        lock_profit_r=0.3,
        trail_min_profit_r=1.0,
        profit_r=1.2,
    )
    assert cap_idle == 3665.8