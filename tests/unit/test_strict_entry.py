"""Isolation and policy tests for shadow/dry-run strict entry rules."""
from __future__ import annotations

from types import SimpleNamespace

from pa_agent.mt5_bridge.execution_gate import GateContext, evaluate_execution_gate
from pa_agent.mt5_bridge.live_lanes import resolve_mt5_live_lanes
from pa_agent.strict_entry import (
    STRICT_ENTRY_LANE_ID,
    apply_strict_entry_to_stage2,
    climax_or_transitioning,
    is_confirmed_retest,
    should_block_planned_limit_in_climax,
    strict_entry_rules_apply,
    strict_stop_floor_params,
)
from pa_agent.util.trade_metrics import min_stop_risk_required, stop_risk_too_tight_message


def _settings(
    *,
    mode: str = "nonlive_shadow_or_dry_run",
    dry_run: bool = False,
    live_lanes: list[str] | None = None,
    atr: float = 0.50,
    med: float = 0.70,
    block: bool = True,
) -> SimpleNamespace:
    if live_lanes is None:
        live_lanes = ["no_htf", "no_cap"]
    return SimpleNamespace(
        general=SimpleNamespace(
            strict_entry_rules_mode=mode,
            strict_entry_shadow_lane=STRICT_ENTRY_LANE_ID,
            strict_block_planned_limit_in_climax=block,
            mt5_live_lanes=list(live_lanes),
            shadow_scenarios_enabled=True,
            shadow_scenario_lanes=["no_htf", "no_cap", STRICT_ENTRY_LANE_ID],
        ),
        mt5_execution=SimpleNamespace(dry_run=dry_run),
        risk=SimpleNamespace(
            min_stop_risk_atr=0.35,
            min_stop_median_range_ratio=0.6,
            strict_min_stop_risk_atr=atr,
            strict_min_stop_median_range_ratio=med,
        ),
    )


def _limit_stage2(entry: float = 3656.68, sl: float = 3651.41, tp: float = 3665.0) -> dict:
    return {
        "decision": {
            "order_type": "限价单",
            "order_direction": "做多",
            "entry_price": entry,
            "stop_loss_price": sl,
            "take_profit_price": tp,
            "reasoning": "等回撤到支撑挂限价，不追。",
        }
    }


def test_rules_do_not_apply_to_live_production_or_live_shadow() -> None:
    s = _settings(dry_run=False, live_lanes=["no_htf", "no_cap"])
    assert not strict_entry_rules_apply(s, lane_id="production")
    assert not strict_entry_rules_apply(s, lane_id="no_htf")
    assert not strict_entry_rules_apply(s, lane_id="no_cap")
    assert strict_entry_rules_apply(s, lane_id="confirm_retest")
    assert "confirm_retest" not in resolve_mt5_live_lanes(s)
    assert "production" not in resolve_mt5_live_lanes(s)


def test_rules_apply_on_dry_run_even_for_production() -> None:
    s = _settings(dry_run=True, live_lanes=["production", "no_htf"])
    assert strict_entry_rules_apply(s, lane_id="production")
    assert strict_entry_rules_apply(s, lane_id="confirm_retest")


def test_mode_off_never_applies() -> None:
    s = _settings(mode="off", dry_run=True)
    assert not strict_entry_rules_apply(s, lane_id="production")
    assert not strict_entry_rules_apply(s, lane_id="confirm_retest")


def test_dry_run_only_ignores_paper_lane_when_not_dry() -> None:
    s = _settings(mode="dry_run_only", dry_run=False)
    assert not strict_entry_rules_apply(s, lane_id="confirm_retest")
    s2 = _settings(mode="dry_run_only", dry_run=True)
    assert strict_entry_rules_apply(s2, lane_id="production")


def test_paper_lane_never_counts_as_live_mt5_even_if_listed() -> None:
    # Isolation belt: confirm_retest is not a legal mt5_live_lanes id.
    s = _settings(dry_run=False, live_lanes=["no_htf", "no_cap", "confirm_retest"])
    assert "confirm_retest" not in resolve_mt5_live_lanes(s)
    assert strict_entry_rules_apply(s, lane_id="confirm_retest")


def test_block_dec1_style_shallow_support_limit() -> None:
    # 2026-12-01 evening: climax warning / transitioning, planned limit, no retest pattern
    s1 = {
        "climax_risk": "warning",
        "market_phase": "transitioning",
        "cycle_position": "broad_channel",
        "direction": "neutral",
        "detected_patterns": ["breakout_failure", "failed_signal", "middle_range"],
        "bar_analysis": {"always_in": "long", "signal_bar": {"pattern": "none", "quality": "invalid", "bar": None}},
    }
    assert climax_or_transitioning(s1)
    assert not is_confirmed_retest(s1, _limit_stage2())
    assert should_block_planned_limit_in_climax(s1, _limit_stage2())
    s = _settings()
    out = apply_strict_entry_to_stage2(_limit_stage2(), s1, settings=s, lane_id="confirm_retest")
    assert out["decision"]["order_type"] == "不下单"
    assert out["decision"]["_strict_entry"]["blocked_planned_limit"] is True


def test_allow_confirmed_breakout_pullback_like_dec2() -> None:
    # 2026-12-02 winner: also climax warning + transitioning, but breakout_pullback present
    s1 = {
        "climax_risk": "warning",
        "market_phase": "transitioning",
        "cycle_position": "trending_tr",
        "direction": "bullish",
        "detected_patterns": ["always_in", "ail", "breakout_test", "breakout_pullback"],
        "bar_analysis": {"always_in": "long", "signal_bar": {"pattern": "none", "quality": "invalid", "bar": None}},
    }
    assert climax_or_transitioning(s1)
    assert is_confirmed_retest(s1, _limit_stage2(3628.82, 3622.4, 3639.14))
    assert not should_block_planned_limit_in_climax(s1, _limit_stage2(3628.82, 3622.4, 3639.14))
    s = _settings()
    out = apply_strict_entry_to_stage2(
        _limit_stage2(3628.82, 3622.4, 3639.14), s1, settings=s, lane_id="confirm_retest"
    )
    assert out["decision"]["order_type"] == "限价单"
    assert out["decision"]["_strict_entry"]["blocked_planned_limit"] is False
    assert out["decision"]["_strict_stop_floor"] == {"atr_mult": 0.50, "med_ratio": 0.70}


def test_stable_phase_without_climax_not_blocked() -> None:
    s1 = {
        "climax_risk": "none",
        "market_phase": "stable",
        "detected_patterns": ["ais"],
        "bar_analysis": {"signal_bar": {"pattern": "none", "quality": "invalid", "bar": None}},
    }
    assert not should_block_planned_limit_in_climax(s1, _limit_stage2())


def test_qualified_signal_bar_is_not_blocked() -> None:
    s1 = {
        "climax_risk": "triggered",
        "market_phase": "transitioning",
        "detected_patterns": ["sps"],
        "bar_analysis": {"signal_bar": {"pattern": "h2", "quality": "strong", "bar": "K2"}},
    }
    assert not should_block_planned_limit_in_climax(s1, _limit_stage2())


def test_production_apply_is_noop_when_not_dry_run() -> None:
    s = _settings(dry_run=False)
    s1 = {
        "climax_risk": "warning",
        "market_phase": "transitioning",
        "detected_patterns": ["breakout_failure"],
        "bar_analysis": {"signal_bar": {"pattern": "none", "quality": "invalid", "bar": None}},
    }
    src = _limit_stage2()
    out = apply_strict_entry_to_stage2(src, s1, settings=s, lane_id="production")
    assert out["decision"]["order_type"] == "限价单"
    assert "_strict_entry" not in out["decision"]


def test_dec1_stop_floor_values() -> None:
    """2026-12-01 19:03 reject 4.27; 19:18 pass 5.27 then swept.

    Old floor max(0.35*6.397, 0.6*8.19)=4.914; new max(0.50*6.397, 0.70*8.19)=5.733.
    """
    atr, med = 6.397, 8.19
    old = SimpleNamespace(min_stop_risk_atr=0.35, min_stop_median_range_ratio=0.6)
    new = SimpleNamespace(min_stop_risk_atr=0.50, min_stop_median_range_ratio=0.70)
    old_floor = min_stop_risk_required(risk_settings=old, atr=atr, median_range=med)
    new_floor = min_stop_risk_required(risk_settings=new, atr=atr, median_range=med)
    assert abs(old_floor - 4.914) < 0.01
    assert abs(new_floor - 5.733) < 0.01
    assert stop_risk_too_tight_message(4.27, old_floor, atr=atr, median_range=med)
    assert stop_risk_too_tight_message(5.27, new_floor, atr=atr, median_range=med)
    assert stop_risk_too_tight_message(5.27, old_floor, atr=atr, median_range=med) is None
    # 5.90 still clears the modest new floor
    assert stop_risk_too_tight_message(5.90, new_floor, atr=atr, median_range=med) is None


def test_gate_uses_stamped_strict_floor_not_production() -> None:
    from types import SimpleNamespace as NS

    dec = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 3656.68,
        "stop_loss_price": 3651.41,  # risk 5.27
        "take_profit_price": 3665.0,
        "estimated_win_rate": 50,
        "_strict_stop_floor": {"atr_mult": 0.50, "med_ratio": 0.70},
    }
    ctx = GateContext(
        bid=3658.0,
        ask=3658.3,
        k1_high=3662.0,
        k1_low=3655.0,
        k1_close=3657.0,
        atr=6.397,
        tick=0.01,
        median_range=8.19,
    )
    mt5 = NS(
        gate_crossed_limit_action="skip",
        gate_max_entry_deviation_atr=2.0,
        gate_check_rr=False,
        gate_check_trader_equation=False,
        gate_check_min_stop_risk=True,
        gate_check_k1_stop=False,
    )
    prod_risk = NS(min_rr=1.4, max_tp1_rr=2.2, effective_max_tp1_rr=2.2, min_stop_risk_atr=0.35, min_stop_median_range_ratio=0.6)
    r = evaluate_execution_gate(dec, ctx, mt5_settings=mt5, risk_settings=prod_risk)
    assert not r.allowed
    assert r.reason_code == "gate_stop_too_tight"
    # Without the stamp, the same 5.27 stop still passes production 0.6/0.35
    dec2 = dict(dec)
    dec2.pop("_strict_stop_floor")
    r2 = evaluate_execution_gate(dec2, ctx, mt5_settings=mt5, risk_settings=prod_risk)
    assert r2.allowed, r2.message


def test_strict_stop_floor_params_defaults() -> None:
    atr, med = strict_stop_floor_params(_settings())
    assert atr == 0.50
    assert med == 0.70


def test_confirmed_retest_with_shallow_stop_blocked_when_metrics_given() -> None:
    s1 = {
        "climax_risk": "warning",
        "market_phase": "transitioning",
        "detected_patterns": ["breakout_pullback"],
        "bar_analysis": {"signal_bar": {"pattern": "none", "quality": "invalid", "bar": None}},
    }
    s = _settings()
    out = apply_strict_entry_to_stage2(
        _limit_stage2(3656.68, 3651.41, 3665.0),  # 5.27 risk
        s1,
        settings=s,
        lane_id="confirm_retest",
        atr=6.397,
        median_range=8.19,
    )
    assert out["decision"]["order_type"] == "不下单"
    assert out["decision"]["_strict_entry"]["blocked_tight_stop"] is True
    assert out["decision"]["_strict_entry"]["blocked_planned_limit"] is False
