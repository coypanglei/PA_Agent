from __future__ import annotations

import numpy as np

from pa_engine.features.pattern_rules import (
    RULES,
    evaluate_pattern_rules,
    render_pattern_rules,
)


def _bars(o, h, l, c):
    return np.asarray(o, float), np.asarray(h, float), np.asarray(l, float), np.asarray(c, float)


def test_rule_ids_have_metadata():
    for rid, meta in RULES.items():
        assert meta["name"] and meta["condition"] and meta["source"]


def test_double_top_rule_status_and_evidence():
    o, h, l, c = _bars(
        [100, 102, 105, 108, 109, 108, 106, 104.5, 107, 109, 109.5, 108, 106, 102, 100.5, 99.5],
        [100, 102, 105, 108, 110, 109, 106, 104, 107, 109, 110, 108, 106, 103, 101, 100],
        [99, 101, 104, 107, 109, 108, 105, 103, 106, 108, 109, 107, 105, 102, 100, 99],
        [100, 102, 105, 108, 109.5, 108.5, 106, 104.5, 107, 109, 109.5, 108, 106, 102, 100.5, 99.5],
    )
    rules = evaluate_pattern_rules(h, l, c, atr=np.full(len(h), 2.0), lookback=60)
    by_id = {r.id: r for r in rules}
    assert by_id["R-DT-01"].status == "satisfied"
    assert by_id["R-DT-02"].status == "satisfied"
    assert by_id["R-DT-03"].status == "satisfied"
    ev = dict(by_id["R-DT-02"].evidence)
    assert "break_idx" in ev and "neckline" in by_id["R-DT-01"].as_dict()["evidence"]
    txt = render_pattern_rules(rules)
    assert "R-DT-01" in txt and "satisfied" in txt


def test_not_applicable_when_flat():
    n = 80
    h = np.full(n, 101.0); l = np.full(n, 99.0); c = np.full(n, 100.0)
    rules = evaluate_pattern_rules(h, l, c, atr=np.full(n, 1.0), lookback=40)
    by_id = {r.id: r for r in rules}
    assert by_id["R-DT-01"].status == "not_applicable"
    assert by_id["R-DB-01"].status == "not_applicable"
    assert by_id["R-BT-01"].status == "not_applicable"


def test_breakout_test_rule_evidence():
    # 30 flat bars first so the 20-bar lookback can form a level, then a breakout + retest.
    flat = 30
    o, h, l, c = _bars(
        [100] * flat + [100, 100, 100, 100, 100, 100, 100, 102, 102, 102, 101, 100.8, 102],
        [101] * flat + [101, 101, 101, 101, 101, 101, 101, 102.5, 102.6, 102.7, 102.2, 101.2, 103.2],
        [99] * flat + [99, 99, 99, 99, 99, 99, 99, 100.1, 100.4, 100.2, 100.0, 99.8, 101.0],
        [100] * flat + [100, 100, 100, 100, 100, 100, 100, 102, 102.3, 102.2, 100.5, 100.2, 103],
    )
    rules = evaluate_pattern_rules(h, l, c, atr=np.full(len(h), 1.0), lookback=60)
    by_id = {r.id: r for r in rules}
    assert by_id["R-BT-01"].status == "satisfied"
    ev = dict(by_id["R-BT-01"].evidence)
    assert ev["direction"] == 1 and ev["test_idx"] is not None
