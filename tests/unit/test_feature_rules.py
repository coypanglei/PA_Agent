from __future__ import annotations

from types import SimpleNamespace

from pa_agent.ai.feature_rules import (
    RULES,
    evaluate_feature_rules,
    render_feature_rules,
)


def _features(**over):
    base = dict(
        barbwire_score=0.2, barbwire_candidate=False, overlap_mean_10=0.3,
        doji_inside_ratio_10=0.2, breakout_quality="none", breakout_attempt_type=None,
        hl_count=SimpleNamespace(bull_leg_start_seq=None, bear_leg_start_seq=None,
                                 bull_count=0, bear_count=0, bull_candidate="none",
                                 bear_candidate="none", bar_range="K40-K1"),
        spike_aftermath_hint="none", price_position=0.8, zone="upper_third",
        range_width_atr=3.0, range_high=110.0, range_low=100.0,
        mm_as_tp_ok=False, measured_moves=(), scale_conflict=False,
    )
    base.update(over)
    return SimpleNamespace(**base)


def test_rule_ids_have_metadata():
    for rid, meta in RULES.items():
        assert meta["name"] and meta["condition"] and meta["source"]


def test_feature_rules_cover_all_features():
    rules = evaluate_feature_rules(_features())
    ids = {r.id for r in rules}
    assert ids == {"R-BW-01", "R-BO-01", "R-HL-01", "R-SP-01", "R-RG-01", "R-MM-01", "R-SC-01"}
    txt = render_feature_rules(rules)
    assert "R-BW-01" in txt


def test_range_position_rule_evidence():
    rules = {r.id: r for r in evaluate_feature_rules(_features())}
    ev = dict(rules["R-RG-01"].evidence)
    assert ev["zone"] == "upper_third"
    assert rules["R-RG-01"].status == "satisfied"


def test_barbwire_rule_reflects_candidate():
    rules = {r.id: r for r in evaluate_feature_rules(_features(barbwire_score=0.72, barbwire_candidate=True))}
    assert rules["R-BW-01"].status == "satisfied"


def test_breakout_failure_maps_to_violated():
    rules = {r.id: r for r in evaluate_feature_rules(_features(breakout_quality="failed"))}
    assert rules["R-BO-01"].status == "violated"


def test_hl_count_inactive_is_not_applicable():
    rules = {r.id: r for r in evaluate_feature_rules(_features())}
    assert rules["R-HL-01"].status == "not_applicable"
