"""Unit tests for trade_metrics helpers."""
from __future__ import annotations

from pa_agent.util.trade_metrics import (
    adjust_decision_stop_for_min_risk,
    adjust_decision_stop_for_tp1_rr_cap,
    adjust_decision_tp1_for_min_rr,
    compute_risk_reward,
    format_estimated_win_rate,
    format_estimated_win_rate_reasoning,
    is_long_direction,
    max_risk_reward_ratio,
    min_risk_reward_ratio,
    min_stop_risk_required,
    stop_risk_too_tight_message,
    widen_stop_for_min_risk,
    widen_stop_for_tp1_rr_cap,
)


def test_is_long_direction():
    assert is_long_direction("做多") is True
    assert is_long_direction("做空") is False


def test_compute_risk_reward_short():
    rr = compute_risk_reward(4541, 4510, 4553, "做空")
    assert rr is not None
    assert rr["risk"] == 12
    assert rr["reward"] == 31


def test_rr_bounds_all_stances_share_one_floor() -> None:
    for stance in ("conservative", "balanced", "aggressive", "extreme_aggressive", None):
        assert min_risk_reward_ratio(stance) == 1.0
    assert max_risk_reward_ratio() == 1.0


def test_widen_stop_for_tp1_rr_cap_long():
    # entry=100, tp=110, stop=99 -> risk=1, reward=10, RR=10
    widened = widen_stop_for_tp1_rr_cap(100.0, 110.0, 99.0, "做多", tick=0.01)
    assert widened is not None
    assert widened < 99.0
    rr = compute_risk_reward(100.0, 110.0, widened, "做多")
    assert rr is not None
    assert rr["ratio"] <= 1.0 + 1e-9


def test_widen_stop_for_tp1_rr_cap_short():
    widened = widen_stop_for_tp1_rr_cap(100.0, 90.0, 101.0, "做空", tick=0.01)
    assert widened is not None
    assert widened > 101.0
    rr = compute_risk_reward(100.0, 90.0, widened, "做空")
    assert rr is not None
    assert rr["ratio"] <= 1.0 + 1e-9


def test_widen_stop_for_min_risk_matches_gate_case():
  # 14:12 long: entry 3629, sl 3623.73, min ~5.292
    widened = widen_stop_for_min_risk(
        3629.0,
        3623.73,
        "做多",
        5.292,
        tick=0.01,
    )
    assert widened is not None
    assert widened < 3623.73
    assert 3629.0 - widened >= 5.292 - 1e-9
    assert (
        stop_risk_too_tight_message(3629.0 - widened, 5.292, median_range=8.82) is None
    )


def test_adjust_decision_stop_for_min_risk_mutates_decision():
    from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame

    class _Risk:
        min_stop_risk_atr = 0.35
        min_stop_median_range_ratio = 0.6

    bars = tuple(
        KlineBar(
            seq=i + 1,
            ts_open=float(i),
            open=3630.0,
            high=3638.0,
            low=3624.0,
            close=3632.0,
            volume=1.0,
            closed=True,
        )
        for i in range(20)
    )
    frame = KlineFrame(
        symbol="XAUUSD",
        timeframe="15m",
        bars=bars,
        indicators=IndicatorBundle(ema20=(3630.0,) * 20, atr14=(8.82,) * 20),
        snapshot_ts_local_ms=1,
    )
    decision = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 3629.0,
        "take_profit_price": 3636.71,
        "stop_loss_price": 3623.73,
    }
    min_risk = min_stop_risk_required(risk_settings=_Risk(), kline_frame=frame)
    assert min_risk >= 5.27
    assert adjust_decision_stop_for_min_risk(
        decision, kline_frame=frame, risk_settings=_Risk(), tick=0.01
    )
    rr = compute_risk_reward(
        decision["entry_price"],
        decision["take_profit_price"],
        decision["stop_loss_price"],
        "做多",
    )
    assert rr is not None
    assert float(rr["risk"]) >= min_risk - 1e-9


def test_adjust_tp1_after_min_stop_widen_meets_min_rr_within_resistance():
    class _Risk:
        min_rr = 1.4
        min_stop_risk_atr = 0.35
        min_stop_median_range_ratio = 0.6
        max_tp1_rr = 2.2

    decision = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 3644.0,
        "take_profit_price": 3650.5,
        "take_profit_price_2": 3662.06,
        "stop_loss_price": 3640.72,
    }
    stage1 = {
        "resistance_levels": ["3650.86", "3651.82"],
        "support_levels": ["3640.73", "3636.59"],
    }
    from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame

    bars = tuple(
        KlineBar(
            seq=i + 1,
            ts_open=float(i),
            open=3648.0,
            high=3654.0,
            low=3643.0,
            close=3648.4,
            volume=1.0,
            closed=True,
        )
        for i in range(20)
    )
    frame = KlineFrame(
        symbol="XAUUSD",
        timeframe="15m",
        bars=bars,
        indicators=IndicatorBundle(ema20=(3640.0,) * 20, atr14=(8.2,) * 20),
        snapshot_ts_local_ms=1,
    )
    # Simulate post-gate min-risk widen (17:00 live case: risk ~4.9 after widen).
    decision["stop_loss_price"] = 3639.09
    assert adjust_decision_tp1_for_min_rr(
        decision,
        kline_frame=frame,
        stage1_json=stage1,
        risk_settings=_Risk(),
        decision_stance="balanced",
        tick=0.01,
    )
    rr = compute_risk_reward(
        decision["entry_price"],
        decision["take_profit_price"],
        decision["stop_loss_price"],
        "做多",
    )
    assert rr is not None
    assert float(rr["ratio"]) >= 1.4 - 1e-9
    assert float(decision["take_profit_price"]) <= 3651.82 + 1e-9


def test_adjust_decision_stop_for_tp1_rr_cap_mutates_decision():
    decision = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 100.0,
        "take_profit_price": 110.0,
        "stop_loss_price": 99.0,
    }
    assert adjust_decision_stop_for_tp1_rr_cap(decision, tick=0.01)
    rr = compute_risk_reward(
        decision["entry_price"],
        decision["take_profit_price"],
        decision["stop_loss_price"],
        decision["order_direction"],
    )
    assert rr is not None
    assert rr["ratio"] <= 1.0


def test_format_estimated_win_rate_from_model_field():
    decision = {
        "estimated_win_rate": 47,
        "estimated_win_rate_reasoning": "宽通道顺势，方程用 47%",
    }
    assert format_estimated_win_rate(decision) == "47%"
    assert "47" in format_estimated_win_rate_reasoning(decision)
