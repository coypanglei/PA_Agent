from __future__ import annotations

import numpy as np

from pa_engine.features.patterns import (
    detect_breakout_tests,
    detect_double_patterns,
    wedge_triangle_proxy,
)


def _bars(o, h, l, c):
    return np.asarray(o, float), np.asarray(h, float), np.asarray(l, float), np.asarray(c, float)


def test_double_top_break_and_target():
    o, h, l, c = _bars(
        [100, 102, 105, 108, 109, 108, 106, 104.5, 107, 109, 109.5, 108, 106, 102, 100.5, 99.5],
        [100, 102, 105, 108, 110, 109, 106, 104, 107, 109, 110, 108, 106, 103, 101, 100],
        [99, 101, 104, 107, 109, 108, 105, 103, 106, 108, 109, 107, 105, 102, 100, 99],
        [100, 102, 105, 108, 109.5, 108.5, 106, 104.5, 107, 109, 109.5, 108, 106, 102, 100.5, 99.5],
    )
    ev = detect_double_patterns(h, l, c, atr=np.full(len(h), 2.0))
    tops = [e for e in ev if e.kind == "double_top"]
    assert tops, "expected a double top"
    e = tops[0]
    assert e.second_conf_idx >= e.second_idx + 3  # causal: confirmed swing_n bars later
    assert e.neckline < min(e.first_price, e.second_price)
    assert e.break_idx is not None and e.break_idx >= e.second_conf_idx
    # measured move = neckline - (extreme - neckline)
    assert np.isclose(e.target, e.neckline - (max(e.first_price, e.second_price) - e.neckline))
    assert not e.invalidated


def test_double_top_invalidated_by_new_high():
    # second high equal, then price closes above it before any neckline break
    o, h, l, c = _bars(
        [100, 103, 106, 109, 110, 109, 106, 104, 107, 109, 110, 110, 112, 113, 112, 110],
        [101, 104, 107, 110, 111, 110, 107, 105, 108, 110, 111, 111, 113, 114, 113, 111],
        [99, 102, 105, 108, 109, 108, 105, 103, 106, 108, 109, 109, 111, 112, 110, 108],
        [100, 103, 106, 109, 110.5, 109.5, 106, 104.5, 107, 109.5, 110.5, 110.5, 112, 113, 111, 109],
    )
    ev = detect_double_patterns(h, l, c, atr=np.full(len(h), 2.0), swing_n=1)
    tops = [e for e in ev if e.kind == "double_top"]
    assert tops
    assert any(e.invalidated for e in tops)


def test_no_lookahead_detector_prefix():
    rng = np.random.default_rng(7)
    n = 600
    c = 100 + np.cumsum(rng.normal(0, 0.3, n))
    h = c + rng.uniform(0.1, 0.6, n)
    l = c - rng.uniform(0.1, 0.6, n)
    o = np.r_[c[0], c[:-1]]
    atr = np.full(n, 0.7)
    full = detect_double_patterns(h, l, c, atr=atr, swing_n=2, tol_atr=0.6, max_wait=20)
    for k in (120, 300, 450):
        part = detect_double_patterns(h[:k], l[:k], c[:k], atr=atr[:k], swing_n=2, tol_atr=0.6, max_wait=20)
        # every event whose confirmation is before k must be identical
        full_before = [e.as_dict() for e in full if e.second_conf_idx < k - 1]
        part_before = [e.as_dict() for e in part if e.second_conf_idx < k - 1]
        # break_idx/invalidation may be None in the prefix (not yet observed) -- that is allowed
        assert len(part_before) == len(full_before)
        for a, b in zip(part_before, full_before):
            assert a["kind"] == b["kind"]
            assert a["first_idx"] == b["first_idx"] and a["second_idx"] == b["second_idx"]
            assert a["neckline"] == b["neckline"]
            assert a["second_conf_idx"] == b["second_conf_idx"]


def test_breakout_test_detected():
    o, h, l, c = _bars(
        [100, 100, 100, 100, 100, 100, 100, 102, 102, 102, 101, 100.8, 102],
        [101, 101, 101, 101, 101, 101, 101, 102.5, 102.6, 102.7, 102.2, 101.2, 103.2],
        [99, 99, 99, 99, 99, 99, 99, 100.1, 100.4, 100.2, 100.0, 99.8, 101.0],
        [100, 100, 100, 100, 100, 100, 100, 102, 102.3, 102.2, 100.5, 100.2, 103],
    )
    bt = detect_breakout_tests(h, l, c, lookback=5, atr=np.full(len(h), 1.0), tol_atr=0.2, max_bars=5)
    assert bt
    assert any(x.direction > 0 and x.test_idx is not None for x in bt)


def test_wedge_proxy_shape():
    # three rising highs with shrinking slope and rising lows -> rising wedge
    n = 60
    x = np.arange(n)
    base = 100 + 0.5 * x
    h = base + np.where((x % 12) < 6, 0.8, 0.0) + np.linspace(0, 0.0, n)
    l = base - 0.4
    c = base
    out = wedge_triangle_proxy(h, l, c, swing_n=2, max_pivots=2)
    assert isinstance(out, list)
