from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.features.pattern_rules import evaluate_pattern_rules
from pa_engine.setups.base import Ctx
from pa_engine.setups.pattern_gate import PatternRuleGate, build_pattern_gate
from pa_engine.features.compute import compute_features
from pa_engine.core.types import BarFrame
from tests.engine.helpers import random_walk


def _sig(side=1):
    return Signal(id="s1", setup="range_fade", side=side, entry_type="limit", entry=100.0,
                  stop=99.0, tp1=101.0, tp_remote=103.0, ts=0, expires_ts=1)


def _ctx(n=400, seed=3):
    bars = random_walk(n, seed=seed)
    p = Params(version="t")
    f = compute_features(bars, p.features, p.regime)
    return Ctx(bars=bars, f=f, p=p), p


def test_gate_off_returns_none():
    ctx, p = _ctx()
    gate = PatternRuleGate(p, block=["R-WG-01:satisfied"])
    # disabled params -> build_pattern_gate returns None
    assert build_pattern_gate(p) is None


def test_gate_block_matches_rule_status():
    ctx, p = _ctx()
    gate = PatternRuleGate(p, block=["R-WG-01:satisfied"])
    i = len(ctx.bars) - 1
    rules = evaluate_pattern_rules(
        ctx.bars.high[max(0, i - 260):i + 1], ctx.bars.low[max(0, i - 260):i + 1],
        ctx.bars.close[max(0, i - 260):i + 1], atr=ctx.f.atr[max(0, i - 260):i + 1],
        always_in=ctx.f.always_in[max(0, i - 260):i + 1],
    )
    status = {r.id: r.status for r in rules}
    got = gate(_sig(), ctx, i)
    if status.get("R-WG-01") == "satisfied":
        assert got == "pattern_rule_r_wg_01_satisfied"
    else:
        assert got is None


def test_gate_side_suffix():
    ctx, p = _ctx()
    gate = PatternRuleGate(p, block=["R-WG-01:satisfied:long"])
    i = len(ctx.bars) - 1
    rules = evaluate_pattern_rules(
        ctx.bars.high[max(0, i - 260):i + 1], ctx.bars.low[max(0, i - 260):i + 1],
        ctx.bars.close[max(0, i - 260):i + 1], atr=ctx.f.atr[max(0, i - 260):i + 1],
        always_in=ctx.f.always_in[max(0, i - 260):i + 1],
    )
    status = {r.id: r.status for r in rules}
    long_got = gate(_sig(1), ctx, i)
    short_got = gate(_sig(-1), ctx, i)
    if status.get("R-WG-01") == "satisfied":
        assert long_got is not None and short_got is None
    else:
        assert long_got is None and short_got is None


def test_gate_and_combo_requires_all_conditions():
    ctx, p = _ctx()
    gate = PatternRuleGate(p, block=["R-DT-01:not_applicable+R-WG-01:satisfied"])
    i = len(ctx.bars) - 1
    rules = evaluate_pattern_rules(
        ctx.bars.high[max(0, i - 260):i + 1], ctx.bars.low[max(0, i - 260):i + 1],
        ctx.bars.close[max(0, i - 260):i + 1], atr=ctx.f.atr[max(0, i - 260):i + 1],
        always_in=ctx.f.always_in[max(0, i - 260):i + 1],
    )
    status = {r.id: r.status for r in rules}
    got = gate(_sig(), ctx, i)
    if status.get("R-DT-01") == "not_applicable" and status.get("R-WG-01") == "satisfied":
        assert got is not None and "r_dt_01_not_applicable" in got
    else:
        assert got is None


def test_gate_empty_block_returns_none():
    ctx, p = _ctx()
    gate = PatternRuleGate(p, block=[])
    i = len(ctx.bars) - 1
    assert gate(_sig(), ctx, i) is None
