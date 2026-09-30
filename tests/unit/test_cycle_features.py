"""TDD spec for ``pa_agent.ai.cycle_features`` (周期量化特征).

These tests define the contract for program-side quantification of
``prompt_engineering/市场诊断框架.txt`` 第一层:

  1. 波段序列计数 (HH+HL / LL+LH 组数)  — 决定 broad_channel vs trending_tr
  2. 回撤深度 (回撤 / 推进)             — 框架声明的**唯一主分类依据**
  3. 通道线可画性 (平行性 + 拟合优度)   — 把"趋势线画不稳定"变成可复现判据

Why this module exists: the framework declares 回撤深度 the primary classifier
(``<30% tight / 30–50% normal / 50–78.6% broad``) and explicitly forbids slope
or channel width from overriding it — yet no program-side code computes it.
``decision_nodes._find_swings`` returns prices only (no indices), so leg counts
and retracement ratios are impossible to derive from it.

Design notes baked into this spec:
  * ``bars`` is newest-first (index 0 = newest), matching ``KlineFrame``.
  * Returned pivots are **chronological** (oldest → newest) because leg/group
    reasoning is directional. Each pivot carries ``idx`` (into ``bars``) and
    ``seq`` (bar sequence number) so callers can cross-reference either way.
  * ``extreme_tr`` must NEVER be emitted: 市场诊断框架.txt:202 says it relies on
    model judgement with no hard quantitative threshold.
"""
from __future__ import annotations

import pytest

from pa_agent.ai.cycle_features import (
    BROAD_MAX,
    NORMAL_MAX,
    R2_THRESHOLD,
    TIGHT_MAX,
    ChannelFit,
    CycleFeatures,
    PullbackStats,
    SwingLegCount,
    SwingPoint,
    check_cycle_consistency,
    classify_cycle_state,
    classify_pullback_band,
    compute_cycle_features,
    count_swing_legs,
    find_swing_points,
    fit_channel_lines,
    render_cycle_features,
    segment_pullback_depths,
)
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame


# ── Fixtures / helpers ────────────────────────────────────────────────────────


def _frame_from_path(
    values: list[float],
    *,
    atr: float = 10.0,
    spread: float = 0.0,
) -> KlineFrame:
    """Build a newest-first KlineFrame from a chronological mid-price path.

    ``spread=0`` makes ``high == low == close == value`` so pivot prices equal
    the path values exactly and the arithmetic in assertions stays readable.
    """
    n = len(values)
    bars: list[KlineBar] = []
    for i, v in enumerate(values):
        bars.append(
            KlineBar(
                seq=n - i,                     # oldest bar gets the largest seq
                ts_open=float(i),
                open=float(v),
                high=float(v) + spread,
                low=float(v) - spread,
                close=float(v),
                volume=1.0,
                closed=True,
            )
        )
    bars.reverse()                             # newest first
    return KlineFrame(
        symbol="TEST",
        timeframe="15m",
        bars=tuple(bars),
        indicators=IndicatorBundle(
            ema20=tuple(float(v) for v in reversed(values)),
            atr14=tuple([float(atr)] * n),
        ),
        snapshot_ts_local_ms=1,
    )


# Rising channel: impulse +20, pullback -8  → 回撤 8/20 = 40% (normal_channel).
# Pivots (chronological): H120 L112 H132 L124 H144 L136 H156 L148
RISING_CHANNEL: list[float] = [
    100, 105, 110, 115, 120,        # idx 0-4   impulse → H@4  = 120
    118, 115, 113, 112,             # idx 5-8   pullback → L@8  = 112
    117, 122, 127, 132,             # idx 9-12  impulse → H@12 = 132
    130, 127, 125, 124,             # idx 13-16 pullback → L@16 = 124
    129, 134, 139, 144,             # idx 17-20 impulse → H@20 = 144
    142, 139, 137, 136,             # idx 21-24 pullback → L@24 = 136
    141, 146, 151, 156,             # idx 25-28 impulse → H@28 = 156
    154, 152, 150, 148,             # idx 29-32 pullback → L@32 = 148
    150, 152,                       # idx 33-34 small bounce
]

# Falling channel: mirror of the above → 回撤 40%, LL+LH structure.
FALLING_CHANNEL: list[float] = [
    160, 155, 150, 145, 140,        # → L@4  = 140
    142, 145, 147, 148,             # → H@8  = 148
    143, 138, 133, 128,             # → L@12 = 128
    130, 133, 135, 136,             # → H@16 = 136
    131, 126, 121, 116,             # → L@20 = 116
    118, 121, 123, 124,             # → H@24 = 124
    119, 114, 109, 104,             # → L@28 = 104
    106, 108, 110, 112,             # → H@32 = 112
    110, 108,
]

# Broad channel: impulse +20, pullback -12 → 回撤 12/20 = 60% (broad_channel).
BROAD_CHANNEL: list[float] = [
    100, 105, 110, 115, 120,        # → H@4  = 120
    118, 114, 110, 108,             # → L@8  = 108  (pullback 12)
    113, 118, 123, 128,             # → H@12 = 128
    126, 122, 118, 116,             # → L@16 = 116
    121, 126, 131, 136,             # → H@20 = 136
    134, 130, 126, 124,             # → L@24 = 124
    129, 134, 139, 144,             # → H@28 = 144
    142, 138, 134, 132,             # → L@32 = 132
    136, 140,
]

# Wide oscillation: legs 20 up / 18 down → 回撤 18/20 = 90% → range, NOT a channel,
# even though highs and lows both drift up (HH+HL by the letter of the rule).
WIDE_RANGE: list[float] = [
    100, 105, 110, 115, 120,        # → H@4  = 120
    115, 111, 106, 102,             # → L@8  = 102
    107, 112, 117, 122,             # → H@12 = 122
    117, 113, 108, 104,             # → L@16 = 104
    109, 114, 119, 124,             # → H@20 = 124
    119, 115, 110, 106,             # → L@24 = 106
    111, 116, 121, 126,             # → H@28 = 126
    121, 117, 112, 108,             # → L@32 = 108
    110, 114,
]


# ── find_swing_points ─────────────────────────────────────────────────────────


def test_find_swing_points_detects_alternating_pivots() -> None:
    frame = _frame_from_path(RISING_CHANNEL)
    pivots = find_swing_points(frame.bars, atr=10.0, k=0.5)

    assert [p.kind for p in pivots] == ["H", "L", "H", "L", "H", "L", "H", "L"]
    assert [p.price for p in pivots] == [120.0, 112.0, 132.0, 124.0, 144.0, 136.0, 156.0, 148.0]


def test_find_swing_points_is_chronological_and_maps_idx_to_seq() -> None:
    """Pivots come oldest→newest, and ``bars[p.idx].seq == p.seq`` must hold."""
    frame = _frame_from_path(RISING_CHANNEL)
    n = len(RISING_CHANNEL)
    pivots = find_swing_points(frame.bars, atr=10.0, k=0.5)

    # First pivot is chronological index 4 → bars index (n-1-4), seq (n-4).
    assert pivots[0].idx == n - 1 - 4
    assert pivots[0].seq == n - 4

    # Chronological order means bars index strictly decreasing.
    assert all(a.idx > b.idx for a, b in zip(pivots, pivots[1:]))
    for p in pivots:
        assert frame.bars[p.idx].seq == p.seq


def test_find_swing_points_atr_filter_drops_minor_swings() -> None:
    frame = _frame_from_path(RISING_CHANNEL)
    loose = find_swing_points(frame.bars, atr=10.0, k=0.5)      # threshold = 5
    strict = find_swing_points(frame.bars, atr=10.0, k=2.0)     # threshold = 20

    assert len(loose) == 8
    assert len(strict) < len(loose)


def test_find_swing_points_returns_empty_when_too_few_bars() -> None:
    frame = _frame_from_path([100.0, 101.0, 102.0])
    assert find_swing_points(frame.bars, atr=10.0, k=0.5) == []


# ── segment_pullback_depths ───────────────────────────────────────────────────


def test_segment_pullback_depths_rising_channel_is_40_pct() -> None:
    frame = _frame_from_path(RISING_CHANNEL)
    stats = segment_pullback_depths(find_swing_points(frame.bars, atr=10.0, k=0.5))

    assert isinstance(stats, PullbackStats)
    assert stats.count >= 3
    assert stats.median == pytest.approx(0.40)
    assert stats.latest == pytest.approx(0.40)
    assert all(r == pytest.approx(0.40) for r in stats.ratios)


def test_segment_pullback_depths_falling_channel_is_40_pct() -> None:
    """Retracement ratio must be direction-agnostic (symmetric for down trends)."""
    frame = _frame_from_path(FALLING_CHANNEL)
    stats = segment_pullback_depths(find_swing_points(frame.bars, atr=10.0, k=0.5))

    assert stats.count >= 3
    assert stats.median == pytest.approx(0.40)


def test_segment_pullback_depths_broad_channel_is_60_pct() -> None:
    frame = _frame_from_path(BROAD_CHANNEL)
    stats = segment_pullback_depths(find_swing_points(frame.bars, atr=10.0, k=0.5))

    assert stats.median == pytest.approx(0.60)


def test_segment_pullback_depths_empty_when_insufficient_pivots() -> None:
    stats = segment_pullback_depths(
        [
            SwingPoint(idx=10, seq=11, price=110.0, kind="H"),
            SwingPoint(idx=5, seq=6, price=100.0, kind="L"),
        ]
    )
    assert stats.count == 0
    assert stats.median is None
    assert stats.latest is None


# ── count_swing_legs ──────────────────────────────────────────────────────────


def test_count_swing_legs_rising_channel_has_three_groups() -> None:
    frame = _frame_from_path(RISING_CHANNEL)
    legs = count_swing_legs(find_swing_points(frame.bars, atr=10.0, k=0.5))

    assert isinstance(legs, SwingLegCount)
    assert legs.highs == 4
    assert legs.lows == 4
    assert legs.hh_hl_groups == 3          # 4 highs → 3 consecutive HH+HL pairs
    assert legs.ll_lh_groups == 0
    assert legs.direction == "up"


def test_count_swing_legs_falling_channel_has_three_groups() -> None:
    frame = _frame_from_path(FALLING_CHANNEL)
    legs = count_swing_legs(find_swing_points(frame.bars, atr=10.0, k=0.5))

    assert legs.hh_hl_groups == 0
    assert legs.ll_lh_groups == 3
    assert legs.direction == "down"


def test_count_swing_legs_broken_sequence_keeps_longest_run() -> None:
    """A broken HH+HL sequence must not be counted as a full channel."""
    pivots = [
        SwingPoint(idx=30, seq=31, price=120.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=112.0, kind="L"),
        SwingPoint(idx=22, seq=23, price=132.0, kind="H"),
        SwingPoint(idx=18, seq=19, price=124.0, kind="L"),
        SwingPoint(idx=14, seq=15, price=125.0, kind="H"),   # sequence breaks here
        SwingPoint(idx=10, seq=11, price=130.0, kind="L"),
    ]
    legs = count_swing_legs(pivots)

    assert legs.hh_hl_groups == 1          # only the first HH+HL pair survives
    assert legs.hh_hl_groups < 3


def test_count_swing_legs_finds_run_that_starts_late() -> None:
    """Regression (QMT real data): the run must be the LONGEST, not the leading one.

    Real A-share data produced many ``hh_hl_groups == 0`` because the original
    implementation counted only from the first pair and stopped at the first
    non-increasing pair, discarding a valid run further along the sequence.
    """
    pivots = [
        # Leading pair breaks the pattern (H falls, L falls).
        SwingPoint(idx=40, seq=41, price=130.0, kind="H"),
        SwingPoint(idx=36, seq=37, price=120.0, kind="L"),
        SwingPoint(idx=32, seq=33, price=125.0, kind="H"),
        SwingPoint(idx=28, seq=29, price=118.0, kind="L"),
        # Clean HH+HL run of exactly 3 groups starts here.
        SwingPoint(idx=24, seq=25, price=135.0, kind="H"),
        SwingPoint(idx=20, seq=21, price=128.0, kind="L"),
        SwingPoint(idx=16, seq=17, price=145.0, kind="H"),
        SwingPoint(idx=12, seq=13, price=138.0, kind="L"),
        SwingPoint(idx=8, seq=9, price=155.0, kind="H"),
        SwingPoint(idx=4, seq=5, price=148.0, kind="L"),
    ]
    legs = count_swing_legs(pivots)

    assert legs.hh_hl_groups == 3          # not 0, and not 1


def test_count_swing_legs_finds_late_down_run() -> None:
    """Symmetric case for LL+LH runs starting late."""
    pivots = [
        # Leading pair breaks the pattern (H rises, L rises).
        SwingPoint(idx=40, seq=41, price=120.0, kind="H"),
        SwingPoint(idx=36, seq=37, price=130.0, kind="L"),
        SwingPoint(idx=32, seq=33, price=125.0, kind="H"),
        SwingPoint(idx=28, seq=29, price=132.0, kind="L"),
        # Clean LL+LH run of exactly 3 groups.
        SwingPoint(idx=24, seq=25, price=115.0, kind="H"),
        SwingPoint(idx=20, seq=21, price=122.0, kind="L"),
        SwingPoint(idx=16, seq=17, price=105.0, kind="H"),
        SwingPoint(idx=12, seq=13, price=112.0, kind="L"),
        SwingPoint(idx=8, seq=9, price=95.0, kind="H"),
        SwingPoint(idx=4, seq=5, price=102.0, kind="L"),
    ]
    legs = count_swing_legs(pivots)

    assert legs.ll_lh_groups == 3


def test_count_swing_legs_alternating_whipsaw_scores_zero() -> None:
    """Highs rising while lows fall is not HH+HL (that is a broadening range)."""
    pivots = [
        SwingPoint(idx=40, seq=41, price=120.0, kind="H"),
        SwingPoint(idx=36, seq=37, price=120.0, kind="L"),
        SwingPoint(idx=32, seq=33, price=130.0, kind="H"),
        SwingPoint(idx=28, seq=29, price=110.0, kind="L"),
        SwingPoint(idx=24, seq=25, price=140.0, kind="H"),
        SwingPoint(idx=20, seq=21, price=100.0, kind="L"),
    ]
    legs = count_swing_legs(pivots)

    assert legs.hh_hl_groups == 0
    assert legs.ll_lh_groups == 0
    assert legs.direction == "none"


# ── direction 必须反映整体趋势，而非最长局部连续段 ──────────────────────────
#
# 真实数据回归（300750 宁德时代 日线，K100 窗口）：
#   高点 449.0 → 341.8（−23.9%）、低点 405.4 → 295.5（−27.1%），整体明确下跌。
#   但窗口中段存在一段反弹（高点 378.6→389.6→402.4→408.6），
#   「最长连续段」算法把它算成 HH+HL 3 组 > LL+LH 2 组，于是报 direction="up"，
#   与真实趋势相反。direction 必须按首尾枢轴净变化判定。


def test_direction_uses_net_change_not_longest_local_run() -> None:
    """整体下跌中的局部反弹不得让 direction 变成 up（真实 300750 回归）。"""
    pivots = [
        SwingPoint(idx=98, seq=99, price=449.0, kind="H"),
        SwingPoint(idx=95, seq=96, price=405.4, kind="L"),
        SwingPoint(idx=86, seq=87, price=436.8, kind="H"),
        SwingPoint(idx=78, seq=79, price=378.6, kind="L"),
        # 中部反弹：高点与低点同步抬高（局部最长 HH+HL 段）
        SwingPoint(idx=55, seq=56, price=378.6, kind="H"),
        SwingPoint(idx=52, seq=53, price=352.4, kind="L"),
        SwingPoint(idx=47, seq=48, price=402.4, kind="H"),
        SwingPoint(idx=45, seq=46, price=380.0, kind="L"),
        SwingPoint(idx=39, seq=40, price=408.6, kind="H"),
        SwingPoint(idx=38, seq=39, price=382.6, kind="L"),
        # 末段破位下跌
        SwingPoint(idx=16, seq=17, price=326.0, kind="L"),
        SwingPoint(idx=7, seq=8, price=295.5, kind="L"),
    ]
    legs = count_swing_legs(pivots)

    assert legs.direction == "down", (
        f"整体 449→295 明显下跌，direction 不应为 {legs.direction!r}"
    )


def test_direction_up_for_clean_uptrend() -> None:
    pivots = [
        SwingPoint(idx=40, seq=41, price=120.0, kind="H"),
        SwingPoint(idx=36, seq=37, price=112.0, kind="L"),
        SwingPoint(idx=30, seq=31, price=132.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=124.0, kind="L"),
        SwingPoint(idx=20, seq=21, price=144.0, kind="H"),
        SwingPoint(idx=16, seq=17, price=136.0, kind="L"),
    ]
    assert count_swing_legs(pivots).direction == "up"


def test_direction_down_for_clean_downtrend() -> None:
    pivots = [
        SwingPoint(idx=40, seq=41, price=160.0, kind="H"),
        SwingPoint(idx=36, seq=37, price=150.0, kind="L"),
        SwingPoint(idx=30, seq=31, price=148.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=138.0, kind="L"),
        SwingPoint(idx=20, seq=21, price=136.0, kind="H"),
        SwingPoint(idx=16, seq=17, price=126.0, kind="L"),
    ]
    assert count_swing_legs(pivots).direction == "down"


def test_direction_none_when_highs_and_lows_disagree() -> None:
    """高点抬高、低点降低（扩张形态）→ 无明确方向。"""
    pivots = [
        SwingPoint(idx=40, seq=41, price=120.0, kind="H"),
        SwingPoint(idx=36, seq=37, price=130.0, kind="L"),
        SwingPoint(idx=30, seq=31, price=130.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=120.0, kind="L"),
        SwingPoint(idx=20, seq=21, price=140.0, kind="H"),
        SwingPoint(idx=16, seq=17, price=110.0, kind="L"),
    ]
    assert count_swing_legs(pivots).direction == "none"


def test_count_swing_legs_empty_pivots() -> None:
    legs = count_swing_legs([])
    assert legs.highs == 0
    assert legs.lows == 0
    assert legs.hh_hl_groups == 0
    assert legs.ll_lh_groups == 0
    assert legs.direction == "none"


# ── fit_channel_lines ─────────────────────────────────────────────────────────


def test_fit_channel_lines_parallel_rails_are_drawable() -> None:
    pivots = [
        SwingPoint(idx=30, seq=31, price=110.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=100.0, kind="L"),
        SwingPoint(idx=22, seq=23, price=112.0, kind="H"),
        SwingPoint(idx=18, seq=19, price=102.0, kind="L"),
        SwingPoint(idx=14, seq=15, price=114.0, kind="H"),
        SwingPoint(idx=10, seq=11, price=104.0, kind="L"),
        SwingPoint(idx=6, seq=7, price=116.0, kind="H"),
        SwingPoint(idx=2, seq=3, price=106.0, kind="L"),
    ]
    fit = fit_channel_lines(pivots)

    assert isinstance(fit, ChannelFit)
    assert fit.r2_high == pytest.approx(1.0)
    assert fit.r2_low == pytest.approx(1.0)
    assert fit.slope_diff_rel == pytest.approx(0.0)
    assert fit.parallel is True
    assert fit.drawable is True


def test_fit_channel_lines_converging_rails_are_not_parallel() -> None:
    """Highs drift +2/leg while lows drift +5/leg → rails converge, no channel."""
    pivots = [
        SwingPoint(idx=30, seq=31, price=110.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=100.0, kind="L"),
        SwingPoint(idx=22, seq=23, price=112.0, kind="H"),
        SwingPoint(idx=18, seq=19, price=105.0, kind="L"),
        SwingPoint(idx=14, seq=15, price=114.0, kind="H"),
        SwingPoint(idx=10, seq=11, price=110.0, kind="L"),
        SwingPoint(idx=6, seq=7, price=116.0, kind="H"),
        SwingPoint(idx=2, seq=3, price=115.0, kind="L"),
    ]
    fit = fit_channel_lines(pivots)

    assert fit.slope_diff_rel is not None
    assert fit.slope_diff_rel > 0.30
    assert fit.parallel is False
    assert fit.drawable is False


def test_fit_channel_lines_insufficient_points_is_not_drawable() -> None:
    fit = fit_channel_lines(
        [
            SwingPoint(idx=10, seq=11, price=110.0, kind="H"),
            SwingPoint(idx=5, seq=6, price=100.0, kind="L"),
        ]
    )
    assert fit.drawable is False
    assert fit.r2_high is None
    assert fit.r2_low is None


def test_r2_threshold_calibrated_for_real_data() -> None:
    """R² 门槛按真实 A 股数据校准为 0.70（原 0.85 过严，仅 6/11 达标）."""
    assert R2_THRESHOLD == pytest.approx(0.70)


def test_fit_channel_lines_accepts_moderate_r2_above_threshold() -> None:
    """真实数据常见 R²≈0.75 的通道：校准后应判为可画，旧阈值 0.85 会误杀."""
    # Highs and lows both rise with mild noise → R² in the 0.7–0.85 band.
    pivots = [
        SwingPoint(idx=30, seq=31, price=110.0, kind="H"),
        SwingPoint(idx=26, seq=27, price=100.0, kind="L"),
        SwingPoint(idx=22, seq=23, price=116.0, kind="H"),
        SwingPoint(idx=18, seq=19, price=104.0, kind="L"),
        SwingPoint(idx=14, seq=15, price=114.0, kind="H"),
        SwingPoint(idx=10, seq=11, price=108.0, kind="L"),
        SwingPoint(idx=6, seq=7, price=122.0, kind="H"),
        SwingPoint(idx=2, seq=3, price=112.0, kind="L"),
    ]
    fit = fit_channel_lines(pivots)

    assert fit.r2_high is not None and fit.r2_low is not None
    assert fit.r2_high > 0.70 and fit.r2_low > 0.70
    assert fit.r2_high < 0.99        # genuinely noisy, not a perfect line
    assert fit.parallel is True
    assert fit.drawable is True


# ── classify_pullback_band ────────────────────────────────────────────────────


def test_band_thresholds_match_framework() -> None:
    assert (TIGHT_MAX, NORMAL_MAX, BROAD_MAX) == (0.30, 0.50, 0.786)


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [
        (0.0, "tight"),
        (0.15, "tight"),
        (0.299, "tight"),
        (0.30, "normal"),
        (0.40, "normal"),
        (0.499, "normal"),
        (0.50, "broad"),
        (0.60, "broad"),
        (0.785, "broad"),
        (0.786, "range"),
        (0.90, "range"),
        (1.0, "range"),
    ],
)
def test_classify_pullback_band_boundaries(ratio: float, expected: str) -> None:
    assert classify_pullback_band(ratio) == expected


def test_classify_pullback_band_none_for_missing_ratio() -> None:
    assert classify_pullback_band(None) is None


# ── compute_cycle_features ────────────────────────────────────────────────────


def test_compute_cycle_features_normal_channel() -> None:
    features = compute_cycle_features(_frame_from_path(RISING_CHANNEL))

    assert isinstance(features, CycleFeatures)
    assert features.band == "normal"
    assert features.suggested_cycle == "normal_channel"
    assert features.confidence > 0.5


def test_compute_cycle_features_broad_channel() -> None:
    features = compute_cycle_features(_frame_from_path(BROAD_CHANNEL))

    assert features.band == "broad"
    assert features.suggested_cycle == "broad_channel"


def test_compute_cycle_features_pullback_overrides_leg_count() -> None:
    """框架: 回撤 ≥78.6% 时即使结构与可画线都满足通道条件，也归为区间.

    WIDE_RANGE has 3 consecutive HH+HL groups and drawable parallel lines
    (which alone would suggest a channel) but a 90% retracement → the range
    band wins, matching "HH+HL 结构本身不足以否定区间属性".
    """
    features = compute_cycle_features(_frame_from_path(WIDE_RANGE))

    assert features.legs.hh_hl_groups == 3          # structure looks channel-ish
    assert features.fit.drawable is True            # lines are drawable
    assert features.band == "range"                 # but retracement wins
    assert features.suggested_cycle == "trading_range"
    assert features.channel_confirmed is False


def test_compute_cycle_features_never_returns_extreme_tr() -> None:
    """市场诊断框架.txt:202 — extreme_tr has no hard quantitative threshold."""
    for path in (RISING_CHANNEL, BROAD_CHANNEL, WIDE_RANGE, FALLING_CHANNEL):
        features = compute_cycle_features(_frame_from_path(path))
        assert features.suggested_cycle != "extreme_tr"
        assert features.suggested_cycle != "unknown"


def test_compute_cycle_features_low_confidence_when_too_few_pivots() -> None:
    features = compute_cycle_features(_frame_from_path([120.0, 110.0, 105.0, 120.0, 108.0, 130.0]))

    assert features.confidence == 0.0
    assert features.suggested_cycle is None
    assert features.band is None


def test_compute_cycle_features_note_is_chinese_and_quotes_pullback() -> None:
    features = compute_cycle_features(_frame_from_path(RISING_CHANNEL))

    assert "回撤" in features.note
    assert "40.0%" in features.note


def test_compute_cycle_features_window_limits_lookback() -> None:
    """window=20 must only consider the newest 20 bars."""
    frame = _frame_from_path(RISING_CHANNEL)
    wide = compute_cycle_features(frame, window=40)
    narrow = compute_cycle_features(frame, window=20)

    assert len(narrow.pivots) < len(wide.pivots)


# ── 判定树闸门：波段组数 + 可画线是前置条件（QMT 真实数据回归） ──────────────
#
# 框架判定树（市场诊断框架.txt:245）：
#   第二步（通道态）：波段序列是否达到3组以上**且**可画出平行趋势线？
#     是 → 才进入回撤深度判断（tight / normal / broad）
#     否（仅2组序列，或趋势线画不稳定）→ trending_tr
#   第三步（区间态）：组数不足 → trading_range
#
# 真实数据回归背景：14 个 A 股样本中仅 1 个达到 3 组波段，若让回撤深度
# 绕过闸门直接决定通道类型，会把 8 个样本误报为 broad_channel。


def test_classify_cycle_state_requires_groups_and_drawable() -> None:
    """组数 ≥3 且可画线 → 才按回撤带输出通道类型。"""
    legs = SwingLegCount(highs=4, lows=4, hh_hl_groups=3, ll_lh_groups=0, direction="up")
    fit = ChannelFit(r2_high=0.95, r2_low=0.95, slope_diff_rel=0.05, parallel=True, drawable=True)

    assert classify_cycle_state(legs, "tight", fit) == "tight_channel"
    assert classify_cycle_state(legs, "normal", fit) == "normal_channel"
    assert classify_cycle_state(legs, "broad", fit) == "broad_channel"


def test_classify_cycle_state_trending_tr_when_lines_not_drawable() -> None:
    """组数够但趋势线画不稳 → trending_tr，不得凭回撤深度报通道。"""
    legs = SwingLegCount(highs=4, lows=4, hh_hl_groups=3, ll_lh_groups=0, direction="up")
    fit = ChannelFit(r2_high=0.40, r2_low=0.35, slope_diff_rel=0.10, parallel=True, drawable=False)

    assert classify_cycle_state(legs, "broad", fit) == "trending_tr"
    assert classify_cycle_state(legs, "normal", fit) == "trending_tr"


def test_classify_cycle_state_trending_tr_when_only_two_groups() -> None:
    """仅 2 组序列 → trending_tr（框架明确点名的情况）。"""
    legs = SwingLegCount(highs=3, lows=3, hh_hl_groups=2, ll_lh_groups=0, direction="up")
    fit = ChannelFit(r2_high=0.99, r2_low=0.99, slope_diff_rel=0.02, parallel=True, drawable=True)

    assert classify_cycle_state(legs, "broad", fit) == "trending_tr"
    assert classify_cycle_state(legs, "tight", fit) == "trending_tr"


def test_classify_cycle_state_range_when_no_ordered_sequence() -> None:
    """组数 <2 → 区间态 → trading_range。"""
    legs = SwingLegCount(highs=3, lows=3, hh_hl_groups=1, ll_lh_groups=0, direction="up")
    fit = ChannelFit(r2_high=0.99, r2_low=0.99, slope_diff_rel=0.02, parallel=True, drawable=True)

    assert classify_cycle_state(legs, "normal", fit) == "trading_range"

    empty = SwingLegCount()
    assert classify_cycle_state(empty, "tight", fit) == "trading_range"


def test_classify_cycle_state_range_band_always_wins() -> None:
    """回撤 ≥78.6% → 区间，即使组数与可画线都满足通道条件。"""
    legs = SwingLegCount(highs=4, lows=4, hh_hl_groups=3, ll_lh_groups=0, direction="up")
    fit = ChannelFit(r2_high=0.99, r2_low=0.99, slope_diff_rel=0.02, parallel=True, drawable=True)

    assert classify_cycle_state(legs, "range", fit) == "trading_range"


def test_classify_cycle_state_uses_the_stronger_direction() -> None:
    """HH+HL 与 LL+LH 取较大者作为组数依据。"""
    legs = SwingLegCount(highs=5, lows=5, hh_hl_groups=1, ll_lh_groups=4, direction="down")
    fit = ChannelFit(r2_high=0.99, r2_low=0.99, slope_diff_rel=0.02, parallel=True, drawable=True)

    assert classify_cycle_state(legs, "normal", fit) == "normal_channel"


def test_compute_cycle_features_exposes_gate_flags() -> None:
    """必须暴露闸门判定结果，便于排查"为何不是通道"。"""
    rising = compute_cycle_features(_frame_from_path(RISING_CHANNEL))
    assert rising.channel_confirmed is True

    wide = compute_cycle_features(_frame_from_path(WIDE_RANGE))
    assert wide.band == "range"
    assert wide.channel_confirmed is False


# ── render_cycle_features ─────────────────────────────────────────────────────


def test_render_cycle_features_is_prompt_ready() -> None:
    text = render_cycle_features(compute_cycle_features(_frame_from_path(RISING_CHANNEL)))

    assert "波段序列" in text
    assert "回撤" in text
    assert "normal_channel" in text


def test_render_cycle_features_handles_missing_evidence() -> None:
    text = render_cycle_features(
        compute_cycle_features(_frame_from_path([120.0, 110.0, 105.0, 120.0, 108.0, 130.0]))
    )
    assert isinstance(text, str)
    assert text  # must still produce an explicit "insufficient" note, never ""


# ── check_cycle_consistency（告警式，不产生校验失败） ─────────────────────────


def test_consistency_warns_when_model_claims_channel_without_gate() -> None:
    """真实数据场景：模型报 broad_channel，但只有 1 组波段 → 应告警。"""
    frame = _frame_from_path(RISING_CHANNEL)
    # 人为制造闸门不通过：篡改为无序列的区间数据
    range_frame = _frame_from_path(WIDE_RANGE)

    warnings = check_cycle_consistency({"cycle_position": "broad_channel"}, range_frame)
    assert warnings
    assert any("闸门未通过" in w or "程序倾向" in w for w in warnings)

    # 对照组：干净通道数据 + 正确结论 → 无告警
    assert check_cycle_consistency({"cycle_position": "normal_channel"}, frame) == []


def test_consistency_warns_on_band_mismatch() -> None:
    """双方都是通道但档位不同 → 提示复核回撤深度。"""
    frame = _frame_from_path(RISING_CHANNEL)   # 程序倾向 normal_channel (40%)
    warnings = check_cycle_consistency({"cycle_position": "tight_channel"}, frame)

    assert warnings
    assert any("normal_channel" in w for w in warnings)


def test_consistency_silent_when_evidence_insufficient() -> None:
    """证据不足时不告警——程序不该在没有把握时指责模型。"""
    sparse = _frame_from_path([120.0, 110.0, 105.0, 120.0, 108.0, 130.0])
    assert check_cycle_consistency({"cycle_position": "trading_range"}, sparse) == []


def test_consistency_silent_for_unknown_and_missing() -> None:
    frame = _frame_from_path(RISING_CHANNEL)
    assert check_cycle_consistency({"cycle_position": "unknown"}, frame) == []
    assert check_cycle_consistency({}, frame) == []
    assert check_cycle_consistency({"cycle_position": ""}, frame) == []
    assert check_cycle_consistency({"cycle_position": None}, frame) == []


def test_consistency_never_raises_on_bad_frame() -> None:
    """异常输入必须降级为告警，绝不抛出（校验链路不能因此中断）。"""
    warnings = check_cycle_consistency({"cycle_position": "normal_channel"}, object())
    assert isinstance(warnings, list)


def test_consistency_does_not_flag_extreme_tr() -> None:
    """extreme_tr 依赖模型综合判断，程序不得据此告警。"""
    frame = _frame_from_path(RISING_CHANNEL)
    assert check_cycle_consistency({"cycle_position": "extreme_tr"}, frame) == []


def test_consistency_warns_when_model_says_range_but_gate_passed() -> None:
    frame = _frame_from_path(RISING_CHANNEL)
    warnings = check_cycle_consistency({"cycle_position": "trading_range"}, frame)

    assert warnings
    assert any("闸门已通过" in w for w in warnings)


# ── json_validator 集成：告警但绝不判失败 ─────────────────────────────────────


def test_validator_logs_cycle_warning_but_still_passes(caplog) -> None:
    """核心契约：周期证据不一致 → 记 warning，但校验仍然 Ok。

    若这里变成失败，模型会被迫改 cycle_position，而它是不可变字段，
    会被 detect_cheat 判为篡改 → 整轮分析失败。
    """
    import json
    import logging

    from pa_agent.ai.json_validator import JsonValidator, Ok

    frame = _frame_from_path(RISING_CHANNEL)   # 程序倾向 normal_channel
    payload = {
        "cycle_position": "broad_channel",     # 故意报成宽通道
        "direction": "bullish",
        "diagnosis_confidence": 70,
        "market_phase": "stable",
        "detected_patterns": [],
        "key_signals": ["x"],
        "htf_context": "bullish",
        "entry_setup": "pullback",
        "strategy_files_needed": ["上涨通道分析识别.txt"],
        "bar_by_bar_summary": [],
        "gate_trace": [],
        "gate_result": "proceed",
    }

    validator = JsonValidator()
    with caplog.at_level(logging.WARNING):
        result = validator.validate(
            "stage1",
            json.dumps(payload, ensure_ascii=False),
            kline_frame=frame,
        )

    assert isinstance(result, Ok), f"周期证据分歧不应判失败，实际: {result}"
    assert any("cycle_consistency" in rec.message for rec in caplog.records)
