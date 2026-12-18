"""Exact offline equivalence against the original per-bar swing implementation."""
from dataclasses import fields
from importlib import import_module

import numpy as np
import pytest

from pa_engine.config import FeatureParams, RegimeParams
from pa_engine.features.compute import Pivots, _swing_levels
from tests.engine.helpers import frame, random_walk

compute = import_module("pa_engine.features.compute")


def legacy_swing_levels(size: int, piv: Pivots):
    """Frozen pre-optimization implementation, used as a differential oracle."""
    last_sh = np.full(size, np.nan)
    prev_sh = np.full(size, np.nan)
    last_sl = np.full(size, np.nan)
    prev_sl = np.full(size, np.nan)
    cur = {True: [np.nan, np.nan], False: [np.nan, np.nan]}
    j = 0
    k = len(piv.idx)
    for i in range(size):
        while j < k and piv.conf[j] <= i:
            hi = bool(piv.is_high[j])
            cur[hi] = [float(piv.price[j]), cur[hi][0]]
            j += 1
        last_sh[i], prev_sh[i] = cur[True]
        last_sl[i], prev_sl[i] = cur[False]
    return last_sh, prev_sh, last_sl, prev_sl


def assert_features_equal(actual, expected):
    for field in fields(actual):
        a, b = getattr(actual, field.name), getattr(expected, field.name)
        if field.name == "pivots":
            for pivot_field in fields(a):
                assert np.array_equal(getattr(a, pivot_field.name),
                                      getattr(b, pivot_field.name), equal_nan=True), pivot_field.name
        elif isinstance(a, np.ndarray):
            assert a.dtype == b.dtype, field.name
            assert np.array_equal(a, b, equal_nan=True), field.name
        else:
            assert a == b, field.name


def compare_full_features(bars, swing_n, monkeypatch):
    fp, rp = FeatureParams(swing_n=swing_n), RegimeParams()
    actual = compute.compute_features(bars, fp, rp)
    with monkeypatch.context() as patch:
        patch.setattr(compute, "_swing_levels", legacy_swing_levels)
        expected = compute.compute_features(bars, fp, rp)
    assert_features_equal(actual, expected)
    return actual


@pytest.mark.parametrize("seed", [0, 1, 7, 42, 20261217])
@pytest.mark.parametrize("swing_n", [1, 2, 3, 7, 20])
def test_random_all_feature_outputs(seed, swing_n, monkeypatch):
    compare_full_features(random_walk(513, seed=seed), swing_n, monkeypatch)


@pytest.mark.parametrize("kind", ["plateau", "flat", "monotonic", "dual", "nan"])
@pytest.mark.parametrize("swing_n", [1, 3, 7])
def test_special_all_feature_outputs(kind, swing_n, monkeypatch):
    if kind == "plateau":
        h = np.tile([101, 102, 110, 110, 110, 102, 101, 100], 12).astype(float)
        l = h - 2
    elif kind == "flat":
        h, l = np.full(96, 101.), np.full(96, 99.)
    elif kind == "monotonic":
        h = 100. + np.arange(96)
        l = h - 2
    else:
        h, l = np.full(96, 101.), np.full(96, 99.)
        h[12::24], l[12::24] = 110., 90.
        if kind == "nan":
            h[20], l[45] = np.nan, np.nan
    bars = frame([(100., high, low, 100.) for high, low in zip(h, l)])
    result = compare_full_features(bars, swing_n, monkeypatch)
    if kind in ("flat", "monotonic"):
        assert len(result.pivots.idx) == 0
    if kind == "dual":
        assert np.any(np.diff(result.pivots.conf) == 0)
        assert list(result.pivots.is_high[:2]) == [True, False]


@pytest.mark.parametrize("size", [0, 1, 12])
def test_empty_pivots(size):
    piv = Pivots(np.array([], dtype=np.int64), np.array([], dtype=np.int64),
                 np.array([], dtype=float), np.array([], dtype=bool))
    for actual, expected in zip(_swing_levels(size, piv), legacy_swing_levels(size, piv)):
        assert actual.dtype == expected.dtype
        assert np.array_equal(actual, expected, equal_nan=True)


@pytest.mark.parametrize("reverse_sides", [False, True])
def test_duplicate_confirmation_nan_and_previous_event(reverse_sides):
    # Repeated same-side events on one bar must update prev before emission.
    # NaN replaces last and is subsequently copied to prev, never skipped.
    conf = np.array([-2, 1, 1, 1, 1, 4, 4, 5, 8, 20])
    high = np.array([True, True, False, True, False, True, True, False, True, False])
    if reverse_sides:
        high = ~high
    piv = Pivots(np.arange(len(conf)), conf,
                 np.array([9., 10., 1., 11., 2., np.nan, 13., np.nan, 15., 99.]), high)
    actual = _swing_levels(12, piv)
    for a, b in zip(actual, legacy_swing_levels(12, piv)):
        assert np.array_equal(a, b, equal_nan=True)
    last_h, prev_h, last_l, prev_l = actual if not reverse_sides else actual[2:] + actual[:2]
    assert last_h[1] == 11. and prev_h[1] == 10.
    assert last_l[1] == 2. and prev_l[1] == 1.
    assert last_h[4] == 13. and np.isnan(prev_h[4])
    assert np.isnan(last_l[5]) and prev_l[5] == 2.
    assert last_h[8] == 15. and prev_h[8] == 13.
    assert np.isnan(last_l[11]) and prev_l[11] == 2.


@pytest.mark.parametrize("seed", [3, 11])
@pytest.mark.parametrize("swing_n", [1, 3, 7])
def test_all_feature_arrays_causal_prefixes(seed, swing_n):
    bars = random_walk(151, seed=seed)
    fp, rp = FeatureParams(swing_n=swing_n), RegimeParams()
    full = compute.compute_features(bars, fp, rp)
    for stop in (1, 2 * swing_n, 2 * swing_n + 1, 50, 100, 150):
        part = compute.compute_features(bars.slice(0, stop), fp, rp)
        for field in fields(part):
            a, b = getattr(part, field.name), getattr(full, field.name)
            if isinstance(a, np.ndarray):
                assert np.array_equal(a, b[:stop], equal_nan=True), field.name
        mask = full.pivots.conf < stop
        for field in fields(part.pivots):
            assert np.array_equal(getattr(part.pivots, field.name),
                                  getattr(full.pivots, field.name)[mask], equal_nan=True)
