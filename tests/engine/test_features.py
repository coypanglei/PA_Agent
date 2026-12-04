import numpy as np
import pytest

from pa_engine.config import FeatureParams, RegimeParams
from pa_engine.features.compute import compute_features
from pa_engine.zones.build import zones_at
from pa_engine.config import ZoneParams

from tests.engine.helpers import frame, random_walk

ARRAYS = [
    "atr", "ema", "med_range", "bull_signal", "bear_signal", "ema_slope_atr", "above_ema_frac",
    "range_height_atr", "ema_crosses", "overlap", "last_sh", "prev_sh", "last_sl", "prev_sl",
    "spike_up", "spike_down", "always_in", "h_count", "h_in_pullback", "h_pullback_low",
    "l_count", "l_in_pullback", "l_pullback_high", "prev_day_high", "prev_day_low", "day_start", "regime",
]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_no_lookahead_every_feature(seed):
    bars = random_walk(900, seed=seed)
    fp, rp = FeatureParams(), RegimeParams()
    full = compute_features(bars, fp, rp)
    for k in (40, 157, 400, 899):
        part = compute_features(bars.slice(0, k), fp, rp)
        for name in ARRAYS:
            a = np.asarray(getattr(part, name))[k - 1]
            b = np.asarray(getattr(full, name))[k - 1]
            assert (np.isnan(a) and np.isnan(b)) or np.isclose(a, b), f"{name} at {k}: {a} vs {b}"


def test_zones_no_lookahead():
    bars = random_walk(700, seed=4)
    fp, rp, zp = FeatureParams(), RegimeParams(), ZoneParams()
    full = compute_features(bars, fp, rp)
    for k in (200, 450, 699):
        part = compute_features(bars.slice(0, k + 1), fp, rp)
        za = [(z.id, round(z.low, 6), round(z.high, 6)) for z in zones_at(bars.slice(0, k + 1), part, k, zp)]
        zb = [(z.id, round(z.low, 6), round(z.high, 6)) for z in zones_at(bars, full, k, zp)]
        assert za == zb


def test_swing_pivot_reported_only_after_confirmation():
    # Peak at bar 5 (high 110); swing_n=3 -> known from bar 8 on.
    highs = [100, 101, 102, 103, 104, 110, 104, 103, 102, 101, 100, 99]
    bars = frame([(h - 1, h, h - 2, h - 1) for h in highs])
    f = compute_features(bars, FeatureParams(swing_n=3), RegimeParams())
    assert np.isnan(f.last_sh[7])
    assert f.last_sh[8] == 110


def test_h2_count_in_bull_pullback():
    # Up leg to 110, two-legged pullback: lower highs, H1 bar, lower high, then H2 bar.
    rows = [(100, 101, 99, 100.5), (100.5, 105, 100, 104.5), (104.5, 110, 104, 109.5),
            (109, 109.5, 106, 106.5),  # lower high -> pullback
            (106.5, 109.8, 106, 109),   # high > prev high -> H1
            (109, 109.2, 105, 105.5),  # lower high
            (105.5, 106, 104, 104.5),  # lower high
            (104.5, 107, 104.2, 106.8)]  # H2
    f = compute_features(frame(rows), FeatureParams(), RegimeParams())
    assert list(f.h_count[3:8]) == [0, 1, 1, 1, 2]
    assert f.h_in_pullback[6]
    assert f.h_pullback_low[7] == 104
