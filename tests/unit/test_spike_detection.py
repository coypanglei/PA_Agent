"""TDD spec for ``pa_agent.ai.spike_detection`` (尖峰量化检测).

框架依据（``prompt_engineering/市场诊断框架.txt:52-61``）的 spike 分级：

  弱尖峰候选 ：恰好 1 根超大突破棒 → **不得输出 cycle_position=spike**，只记
              ``spike_candidate``，禁止追单
  最低可路由 ：≥2 根连续趋势棒，实体重叠 < 30% → 可路由，但只允许 SPS
  标准尖峰   ：3~5 根，实体重叠 < 20%，几乎无上/下尾线 → 允许 SCS/SPS/FFES
  强尖峰/高潮：≥6 根，或出现衰竭信号 → ``climax_risk=warning/triggered``

高潮判定（框架:58）**不靠根数，靠衰竭信号**：长尾线（尾线 > 实体 50%）、
小实体棒（实体 < 均值 30%）、反向趋势棒。"6 根以上"只是加强警告阈值。

为什么需要这个模块
------------------
``cycle_features`` 只能输出 tight/normal/broad_channel 与 trending_tr/trading_range
（5 种），**永远不会输出 spike** —— 它回答的是"这 40 根像不像通道"，压根没评估
尖峰假设。因此 000300 出现「模型报 spike、程序倾向 trending_tr」时，那不是分歧，
而是模块能力边界；一致性检查也因此漏过（spike 不在 channel_types 内）。

本模块与 ``cycle_features`` 的关键差异：

|            | cycle_features      | spike_detection        |
|------------|---------------------|------------------------|
| 判据       | 回撤深度/波段组数/可画线 | 连续趋势棒/实体重叠/尾线 |
| 窗口       | K40（近期结构窗口）    | K8（即时信号窗口）       |
| 依赖枢轴   | 是（100 根仅 3~5 个，脆弱）| 否（直接数趋势棒，样本充足）|

因此 spike 的程序证据远比通道分类可靠，可对硬矛盾直接告警。

设计约束
--------
* 趋势棒判定必须与 ``kline_features._classify_bar`` **完全一致**（模型看到的
  几何特征表用的是同一套分类），但**内联实现**而非 import 私有函数——沿用
  ``decision_nodes._count_trend_bars`` 的既有做法（"inline for independence"）。
  有专门测试锁死两者一致性，防止漂移。
* **绝不输出 extreme_tr**：市场诊断框架.txt:202 规定其依赖模型综合判断。
* 不使用裸 ``except``：只捕获可预期的数据异常类型。
"""
from __future__ import annotations

import pytest

from pa_agent.ai.spike_detection import (
    SPIKE_MIN_BARS,
    SPIKE_OVERLAP_ROUTABLE,
    SPIKE_OVERLAP_STANDARD,
    SPIKE_STANDARD_MAX_BARS,
    SPIKE_STANDARD_MIN_BARS,
    SPIKE_STRONG_BARS,
    SPIKE_WINDOW,
    SpikeDetection,
    check_spike_consistency,
    detect_spike,
)
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame


# ── Helpers ───────────────────────────────────────────────────────────────────


def _frame_from_ohlc(
    rows: list[tuple[float, float, float, float]],
    *,
    atr: float = 10.0,
) -> KlineFrame:
    """Build a newest-first KlineFrame from chronological ``(o, h, l, c)`` rows."""
    n = len(rows)
    bars: list[KlineBar] = []
    for i, (o, h, lo, c) in enumerate(rows):
        bars.append(
            KlineBar(
                seq=n - i,          # oldest → largest seq
                ts_open=float(i),
                open=float(o),
                high=float(h),
                low=float(lo),
                close=float(c),
                volume=1.0,
                closed=True,
            )
        )
    bars.reverse()                  # newest first
    return KlineFrame(
        symbol="TEST",
        timeframe="1d",
        bars=tuple(bars),
        indicators=IndicatorBundle(
            ema20=tuple([0.0] * n),
            atr14=tuple([float(atr)] * n),
        ),
        snapshot_ts_local_ms=1,
    )


def _bear(o: float, l: float, *, body: float = 14.0, rng: float = 16.0) -> tuple:
    """Bear trend bar: open near high, close near low, small wicks."""
    return (o, o + (rng - body - (rng - body) / 2), l, o - body)


# ── 真实数据：000300 沪深300 日线 K2–K5 ────────────────────────────────────────
#
# 2026-09 沪深300 从 ~4700 阴跌至 4345，末端 4 根连续下跌趋势棒加速。
# 这是「模型报 spike、程序倾向 trending_tr」的那个真实案例，程序此前无法验证。
REAL_000300: list[tuple[float, float, float, float]] = [
    (4569.9, 4583.4, 4537.0, 4544.6),   # K5  oldest
    (4547.6, 4547.7, 4513.4, 4517.3),   # K4
    (4499.9, 4500.2, 4439.1, 4439.1),   # K3
    (4423.8, 4423.8, 4323.6, 4340.8),   # K2
    (4335.8, 4359.3, 4324.5, 4345.2),   # K1  newest（inside，非趋势棒）
]


# ── detect_spike: 真实数据 ────────────────────────────────────────────────────


def test_detect_spike_real_000300_is_standard_bearish_spike() -> None:
    """真实 000300：4 根连续下跌趋势棒、实体重叠≈0 → 标准尖峰。"""
    det = detect_spike(_frame_from_ohlc(REAL_000300))

    assert isinstance(det, SpikeDetection)
    assert det.direction == "bearish"
    assert det.bar_count == 4
    assert det.grade == "standard"
    assert det.routable is True
    assert det.seqs == (2, 3, 4, 5)
    assert det.gap_to_k1 == 1              # K1 是 inside，尖峰停在 K2
    assert det.max_body_overlap is not None
    assert det.max_body_overlap < SPIKE_OVERLAP_STANDARD
    assert det.climax_risk == "none"
    assert det.exhaustion_signals == ()


def test_detect_spike_real_000300_note_is_chinese() -> None:
    det = detect_spike(_frame_from_ohlc(REAL_000300))
    assert "尖峰" in det.note
    assert "4" in det.note


def test_detect_spike_real_000300_within_window_8() -> None:
    """默认窗口 K8 应覆盖 K2–K5。"""
    det = detect_spike(_frame_from_ohlc(REAL_000300), window=SPIKE_WINDOW)
    assert det.bar_count == 4


# ── 分级：候选 / 最低可路由 / 标准 / 强 ───────────────────────────────────────


def test_single_big_bar_is_candidate_only_and_not_routable() -> None:
    """1 根超大突破棒 → 弱尖峰候选；框架明令不得输出 spike。"""
    # range=20, ATR=10 → range/ATR=2.0 ≥ 1.5 视为超大
    frame = _frame_from_ohlc([(100.0, 100.0, 80.0, 81.0)], atr=10.0)
    det = detect_spike(frame)

    assert det.grade == "candidate"
    assert det.bar_count == 1
    assert det.routable is False
    assert det.direction == "bearish"


def test_single_small_bar_is_not_a_spike() -> None:
    """1 根普通趋势棒（range/ATR < 1.5）不算尖峰候选。"""
    frame = _frame_from_ohlc([(100.0, 100.5, 95.0, 96.0)], atr=10.0)
    det = detect_spike(frame)

    assert det.grade == "none"
    assert det.routable is False


def test_two_bars_low_overlap_is_minimum_routable() -> None:
    """≥2 根连续趋势棒、重叠 < 30% → 最低可路由。"""
    frame = _frame_from_ohlc(
        [
            (120.0, 121.0, 105.0, 106.0),   # K2
            (106.0, 107.0, 91.0, 92.0),     # K1
        ]
    )
    det = detect_spike(frame)

    assert det.bar_count == 2
    assert det.grade == "minimum"
    assert det.routable is True
    assert det.max_body_overlap < SPIKE_OVERLAP_ROUTABLE


def test_two_bars_high_overlap_is_not_a_spike() -> None:
    """两根趋势棒但实体重叠 ≥30% → 不是尖峰（只是普通趋势）。"""
    frame = _frame_from_ohlc(
        [
            (120.0, 121.0, 105.0, 106.0),   # K2 body (106,120)
            (115.0, 120.0, 104.0, 107.0),   # K1 body (107,115) → 重叠 8/14 ≈ 0.57
        ]
    )
    det = detect_spike(frame)

    assert det.bar_count == 2
    assert det.max_body_overlap >= SPIKE_OVERLAP_ROUTABLE
    assert det.grade == "none"
    assert det.routable is False


def test_six_bars_is_strong_with_climax_warning() -> None:
    """≥6 根 → 强尖峰，climax_risk=warning（无衰竭信号时）。"""
    rows = [
        (200.0, 201.0, 185.0, 186.0),
        (185.0, 186.0, 170.0, 171.0),
        (170.0, 171.0, 155.0, 156.0),
        (155.0, 156.0, 140.0, 141.0),
        (140.0, 141.0, 125.0, 126.0),
        (125.0, 126.0, 110.0, 111.0),
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.bar_count == SPIKE_STRONG_BARS
    assert det.grade == "strong"
    assert det.routable is True
    assert det.climax_risk == "warning"
    assert det.exhaustion_signals == ()


def test_five_bars_is_still_standard() -> None:
    rows = [
        (185.0, 186.0, 170.0, 171.0),
        (170.0, 171.0, 155.0, 156.0),
        (155.0, 156.0, 140.0, 141.0),
        (140.0, 141.0, 125.0, 126.0),
        (125.0, 126.0, 110.0, 111.0),
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.bar_count == SPIKE_STANDARD_MAX_BARS
    assert det.grade == "standard"


# ── 高潮 / 衰竭信号 ───────────────────────────────────────────────────────────


def test_long_tail_triggers_climax() -> None:
    """长尾线（尾线 > 实体 50%）→ climax_risk=triggered。"""
    rows = [
        (124.0, 125.0, 109.0, 110.0),   # K3 实体 14
        (104.0, 108.0, 90.0, 96.0),     # K2 实体 8，下影 (96-90)/18 = 0.33 > 0.5*0.44
        (99.0, 100.0, 84.0, 85.0),      # K1 实体 14
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.bar_count == 3
    assert det.routable is True
    assert "long_tail" in det.exhaustion_signals
    assert det.climax_risk == "triggered"


def test_small_body_triggers_climax() -> None:
    """小实体棒（实体 < 均值 30%）→ climax_risk=triggered。"""
    rows = [
        (140.0, 141.0, 109.0, 110.0),   # K3 实体 30
        (110.0, 111.0, 79.0, 80.0),     # K2 实体 30
        (82.0, 89.0, 78.0, 79.0),       # K1 实体 3（均值 21 的 14%）
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.bar_count == 3
    assert "small_body" in det.exhaustion_signals
    assert det.climax_risk == "triggered"


def test_opposite_trend_bar_after_run_triggers_climax() -> None:
    """序列之后出现反向趋势棒 → climax_risk=triggered。"""
    rows = [
        (140.0, 141.0, 125.0, 126.0),   # K4
        (125.0, 126.0, 110.0, 111.0),   # K3
        (110.0, 110.5, 96.0, 97.0),     # K2 实体 13
        (97.0, 115.0, 96.5, 114.0),     # K1 反向：多头趋势棒
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.direction == "bearish"
    assert det.bar_count == 3
    assert "reverse_bar" in det.exhaustion_signals
    assert det.climax_risk == "triggered"


# ── 边界 / 对称性 ─────────────────────────────────────────────────────────────


def test_bullish_spike_is_symmetric() -> None:
    rows = [
        (100.0, 115.0, 99.0, 114.0),    # K4
        (114.0, 129.0, 113.0, 128.0),   # K3
        (128.0, 143.0, 127.0, 142.0),   # K2
        (142.0, 157.0, 141.0, 156.0),   # K1
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.direction == "bullish"
    assert det.bar_count == 4
    assert det.grade == "standard"
    assert det.routable is True


def test_no_trend_bars_yields_none() -> None:
    """全是十字星/内包棒 → 无尖峰。"""
    rows = [
        (100.0, 101.0, 99.0, 100.2),
        (100.0, 101.0, 99.0, 100.1),
        (100.0, 100.5, 99.5, 100.0),
    ]
    det = detect_spike(_frame_from_ohlc(rows))

    assert det.grade == "none"
    assert det.bar_count == 0
    assert det.direction == "none"
    assert det.seqs == ()
    assert det.routable is False


def test_empty_frame_is_safe() -> None:
    det = detect_spike(_frame_from_ohlc([]))
    assert det.grade == "none"
    assert det.routable is False


def test_never_returns_extreme_tr() -> None:
    """框架:202 — extreme_tr 依赖模型综合判断，程序不得据此输出。"""
    for rows in (REAL_000300, [(200.0, 201.0, 185.0, 186.0)], []):
        det = detect_spike(_frame_from_ohlc(rows))
        assert det.grade != "extreme_tr"


def test_window_limits_lookback() -> None:
    """window=3 时只看最近 3 根，长序列被截断。"""
    rows = [
        (200.0, 201.0, 185.0, 186.0),
        (185.0, 186.0, 170.0, 171.0),
        (170.0, 171.0, 155.0, 156.0),
        (155.0, 156.0, 140.0, 141.0),
        (140.0, 141.0, 125.0, 126.0),
    ]
    full = detect_spike(_frame_from_ohlc(rows), window=8)
    narrow = detect_spike(_frame_from_ohlc(rows), window=3)

    assert full.bar_count == 5
    assert narrow.bar_count == 3


# ── 与 kline_features 的分类一致性（防漂移） ─────────────────────────────────


def test_trend_classification_matches_kline_features() -> None:
    """内联的趋势棒判定必须与 kline_features._classify_bar 完全一致。

    模型看到的几何特征表用 _classify_bar；若两者漂移，spike 检测就会
    与模型看到的 bar_type 对不上。
    """
    from pa_agent.ai.kline_features import _classify_bar
    from pa_agent.ai.spike_detection import _classify_bar_inline

    frame = _frame_from_ohlc(REAL_000300)
    bars = list(frame.bars)
    for i, bar in enumerate(bars):
        prev = bars[i + 1] if i + 1 < len(bars) else None
        high = max(bar.high, bar.low)
        low = min(bar.high, bar.low)
        full = high - low
        body_ratio = abs(bar.close - bar.open) / full if full > 0 else None
        close_pos = max(0.0, min(1.0, (bar.close - low) / full)) if full > 0 else None

        assert _classify_bar_inline(bar, prev) == _classify_bar(
            bar, prev, body_ratio, close_pos
        ), f"K{bar.seq} 分类不一致"


# ── check_spike_consistency（告警式，不产生校验失败） ────────────────────────


def test_consistency_silent_when_model_spike_matches_program() -> None:
    """模型报 spike + 程序确认标准尖峰 → 无告警。"""
    frame = _frame_from_ohlc(REAL_000300)
    assert check_spike_consistency({"cycle_position": "spike"}, frame) == []


def test_consistency_warns_when_model_spike_has_no_evidence() -> None:
    """模型报 spike 但程序找不到连续趋势棒 → 硬矛盾，告警。"""
    flat = _frame_from_ohlc([
        (100.0, 101.0, 99.0, 100.2),
        (100.0, 101.0, 99.0, 100.1),
        (100.0, 100.5, 99.5, 100.0),
    ])
    warnings = check_spike_consistency({"cycle_position": "spike"}, flat)

    assert warnings
    assert any("spike" in w for w in warnings)


def test_consistency_warns_on_single_bar_candidate() -> None:
    """框架明令：1 根超大棒只是候选，不得输出 spike → 告警。"""
    frame = _frame_from_ohlc([(100.0, 100.0, 80.0, 81.0)], atr=10.0)
    warnings = check_spike_consistency({"cycle_position": "spike"}, frame)

    assert warnings
    assert any("候选" in w or "candidate" in w for w in warnings)


def test_consistency_warns_when_model_reports_channel_but_spike_present() -> None:
    """程序检出标准尖峰、模型却报通道/区间 → 告警（尖峰优先于通道）。"""
    frame = _frame_from_ohlc(REAL_000300)
    warnings = check_spike_consistency({"cycle_position": "trending_tr"}, frame)

    assert warnings
    assert any("spike" in w for w in warnings)


def test_consistency_silent_when_no_spike_and_model_reports_range() -> None:
    flat = _frame_from_ohlc([
        (100.0, 101.0, 99.0, 100.2),
        (100.0, 101.0, 99.0, 100.1),
    ])
    assert check_spike_consistency({"cycle_position": "trading_range"}, flat) == []


def test_consistency_silent_for_missing_or_unknown_cycle() -> None:
    frame = _frame_from_ohlc(REAL_000300)
    assert check_spike_consistency({}, frame) == []
    assert check_spike_consistency({"cycle_position": "unknown"}, frame) == []
    assert check_spike_consistency({"cycle_position": ""}, frame) == []


def test_consistency_never_raises_on_bad_frame() -> None:
    warnings = check_spike_consistency({"cycle_position": "spike"}, object())
    assert isinstance(warnings, list)


def test_consistency_does_not_flag_extreme_tr() -> None:
    """extreme_tr 依赖模型综合判断，程序不得据此告警。"""
    frame = _frame_from_ohlc(REAL_000300)
    assert check_spike_consistency({"cycle_position": "extreme_tr"}, frame) == []


# ── 阈值常量与框架一致性 ──────────────────────────────────────────────────────


def test_thresholds_match_framework() -> None:
    assert SPIKE_MIN_BARS == 2
    assert SPIKE_STANDARD_MIN_BARS == 3
    assert SPIKE_STANDARD_MAX_BARS == 5
    assert SPIKE_STRONG_BARS == 6
    assert SPIKE_OVERLAP_ROUTABLE == pytest.approx(0.30)
    assert SPIKE_OVERLAP_STANDARD == pytest.approx(0.20)
    assert SPIKE_WINDOW == 8
