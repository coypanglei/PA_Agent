"""尖峰（Spike）量化检测 —— 补上 ``cycle_features`` 的能力盲区.

背景
----
``cycle_features`` 只能输出 tight/normal/broad_channel 与 trending_tr/trading_range
共 5 种状态，**永远不会输出 ``spike``**：它回答的是"这 40 根像不像通道"，压根没
评估尖峰假设。因此当模型报 ``spike`` 而程序倾向 ``trending_tr`` 时，那不是分歧，
而是模块能力边界——一致性检查也因此漏过（spike 不在 channel_types 内）。

本模块用框架 :52-61 的明文门槛独立检测尖峰：

============ ========================================== ================
级别          判据                                        可否路由
============ ========================================== ================
弱尖峰候选    恰好 1 根超大突破棒（range/ATR ≥ 1.5）        **否**（只记候选）
最低可路由    ≥2 根连续趋势棒，实体重叠 < 30%              是（仅允许 SPS）
标准尖峰      3~5 根，实体重叠 < 20%，几乎无上/下尾线       是（SCS/SPS/FFES）
强尖峰/高潮   ≥6 根，或出现衰竭信号                         是（但禁止追单）
============ ========================================== ================

高潮判定**不靠根数，靠衰竭信号**（框架:58）：长尾线（尾线 > 实体 50%）、
小实体棒（实体 < 均值 30%）、反向趋势棒。"6 根以上"只是加强警告阈值。

与 ``cycle_features`` 的分工
----------------------------
================== ====================== ==========================
                   cycle_features         spike_detection
================== ====================== ==========================
判据               回撤深度/波段组数/可画线  连续趋势棒/实体重叠/尾线
窗口               K40（近期结构窗口）      K8（即时信号窗口）
依赖枢轴           是（100 根仅 3~5 个）    否（直接数趋势棒）
================== ====================== ==========================

两者窗口与判据都不同，**不是竞争关系**：长程看是通道、末端看是尖峰可以同时成立
（Brooks：新趋势比旧趋势更能代表现状）。框架未明确此冲突如何裁决，交由模型裁定。

设计约束
--------
* 趋势棒判定必须与 ``kline_features._classify_bar`` 完全一致（模型看到的几何
  特征表用同一套分类），但**内联实现**而非 import 私有函数——沿用
  ``decision_nodes._count_trend_bars`` 的既有做法（"inline for independence"）。
  有专门测试锁死一致性，防止漂移。
* **绝不输出 extreme_tr**：市场诊断框架.txt:202 规定其依赖模型综合判断。
* 不使用裸 ``except``：只捕获可预期的数据异常类型。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

# ── 框架阈值（市场诊断框架.txt:52-61） ─────────────────────────────────────────

#: 最低可路由尖峰：≥2 根连续趋势棒
SPIKE_MIN_BARS: int = 2
#: 标准尖峰：3~5 根
SPIKE_STANDARD_MIN_BARS: int = 3
SPIKE_STANDARD_MAX_BARS: int = 5
#: 强尖峰/高潮警告：≥6 根（加强阈值，非高潮充分条件）
SPIKE_STRONG_BARS: int = 6

#: 实体重叠门槛：<30% 可路由；<20% 才算标准尖峰
SPIKE_OVERLAP_ROUTABLE: float = 0.30
SPIKE_OVERLAP_STANDARD: float = 0.20

#: 弱尖峰候选：单根 range/ATR 达到此倍数视为"超大突破棒"
SPIKE_CANDIDATE_RANGE_ATR: float = 1.5

#: 默认分析窗口（框架: 即时信号窗口 K8-K1）
SPIKE_WINDOW: int = 8

#: 允许在序列前跳过的非趋势棒数量上限（K1 常为 inside/doji 的停顿棒）
MAX_SKIP_BARS: int = 2

#: 衰竭信号阈值（框架:58）
_EXHAUSTION_WICK_TO_BODY: float = 0.50   # 尾线 > 实体 50%
_EXHAUSTION_SMALL_BODY: float = 0.30     # 实体 < 均值 30%

_TREND_BULL = "trend_bull"
_TREND_BEAR = "trend_bear"


# ── 数据结构 ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SpikeDetection:
    """尖峰检测结果（注入 prompt 的证据 + 一致性检查依据）。"""

    grade: str = "none"          # none | candidate | minimum | standard | strong
    direction: str = "none"      # bullish | bearish | none
    bar_count: int = 0
    seqs: tuple[int, ...] = ()   # 参与序列的 K 线序号（升序=时间正序）
    max_body_overlap: float | None = None
    gap_to_k1: int = 0           # 序列最新一根与 K1 之间隔了几根
    routable: bool = False       # 是否允许输出 cycle_position=spike
    climax_risk: str = "none"    # none | warning | triggered
    exhaustion_signals: tuple[str, ...] = ()
    note: str = ""


# ── 单棒分类（与 kline_features._classify_bar 保持一致） ──────────────────────


def _classify_bar_inline(bar: Any, prev: Any) -> str:
    """内联版单棒分类，语义必须与 ``kline_features._classify_bar`` 完全一致。

    内联而非 import 私有函数：``decision_nodes._count_trend_bars`` 亦采用同样
    做法（"inline for independence"）。有测试锁死两者一致性。
    """
    if prev is not None:
        if bar.high <= prev.high and bar.low >= prev.low:
            return "inside"
        if bar.high >= prev.high and bar.low <= prev.low:
            return "outside_bull" if bar.close >= bar.open else "outside_bear"

    high = max(bar.high, bar.low)
    low = min(bar.high, bar.low)
    full_range = high - low
    if full_range <= 0:
        return "flat"

    body_ratio = abs(bar.close - bar.open) / full_range
    close_position = max(0.0, min(1.0, (bar.close - low) / full_range))
    if body_ratio <= 0.25:
        return "doji"
    if bar.close > bar.open and close_position >= 0.65:
        return _TREND_BULL
    if bar.close < bar.open and close_position <= 0.35:
        return _TREND_BEAR
    return "other"


def _body_bounds(bar: Any) -> tuple[float, float]:
    """实体上下沿（不区分阴阳）。"""
    return (min(bar.open, bar.close), max(bar.open, bar.close))


def _body_overlap(a: Any, b: Any) -> float:
    """两根实体重叠率 = 交集 / 并集。任一实体为零高时返回 0.0。"""
    a_lo, a_hi = _body_bounds(a)
    b_lo, b_hi = _body_bounds(b)
    overlap = max(0.0, min(a_hi, b_hi) - max(a_lo, b_lo))
    union = max(a_hi, b_hi) - min(a_lo, b_lo)
    return overlap / union if union > 0 else 0.0


def _range_atr_ratio(bar: Any, atr: float | None) -> float | None:
    if atr is None or atr <= 0:
        return None
    high = max(bar.high, bar.low)
    low = min(bar.high, bar.low)
    return (high - low) / atr


# ── 序列查找 ─────────────────────────────────────────────────────────────────


def _collect_run(
    bars: Sequence[Any],
    classes: Sequence[str],
    *,
    target: str,
    max_skip: int,
) -> tuple[list[Any], int]:
    """从最新一根起查找连续 ``target`` 趋势棒序列。

    允许在序列前跳过最多 ``max_skip`` 根**非 target** 的棒（含反向趋势棒）：
    K1 常是尖峰后的停顿棒（inside/doji），或已出现反向趋势棒——两者都不该
    让整段尖峰消失，而是分别体现为 ``gap_to_k1`` 与 ``reverse_bar`` 衰竭信号。

    Returns ``(run_newest_first, gap)``。
    """
    gap = 0
    idx = 0
    # 跳过前导非目标棒
    while idx < len(bars) and classes[idx] != target:
        idx += 1
        gap += 1
        if gap > max_skip:
            return [], gap
    if idx >= len(bars):
        return [], gap

    run: list[Any] = []
    while idx < len(bars) and classes[idx] == target:
        run.append(bars[idx])
        idx += 1
    return run, gap


def _exhaustion_signals(
    run: Sequence[Any],
    direction: str,
) -> tuple[str, ...]:
    """检测序列内衰竭信号（框架:58）：长尾线 / 小实体棒。

    ``run`` 为**时间正序**（最旧→最新）。

    ⚠️ 长尾线做**方向性**判定（本模块的关键设计决策）：
    框架原文只写「长尾线（尾线长度 > 实体50%）」未限定方向，但衰竭的语义是
    **趋势极端被拒绝**：

      * 下跌尖峰 → 衰竭体现为**下影线**（低位被买盘拒绝）
      * 上涨尖峰 → 衰竭体现为**上影线**（高位被卖盘拒绝）

    若不分方向，一根下跌趋势棒上的上影线也会被算作衰竭——那其实只是
    "卖方在反弹中继续卖出"，属顺势强势，不是衰竭。真实 000300 的 K5 正是
    这种情况（上影线 13.5 / 实体 25.3 = 53%，勉强过线），方向性判定后
    正确地不再误报。

    反向趋势棒不在此处判定（序列内全是同向棒）；由 :func:`detect_spike`
    通过序列前的 ``gap`` 棒检测。
    """
    signals: list[str] = []
    if not run:
        return ()

    # 长尾线：只检查与趋势反向的那一侧尾线
    for bar in run:
        high = max(bar.high, bar.low)
        low = min(bar.high, bar.low)
        full = high - low
        if full <= 0:
            continue
        body_ratio = abs(bar.close - bar.open) / full
        upper = (high - max(bar.open, bar.close)) / full
        lower = (min(bar.open, bar.close) - low) / full
        wick = lower if direction == "bearish" else upper
        if wick > _EXHAUSTION_WICK_TO_BODY * body_ratio:
            signals.append("long_tail")
            break

    # 小实体棒：实体 < 序列均值 × 30%
    bodies = [abs(b.close - b.open) for b in run]
    if bodies:
        mean_body = sum(bodies) / len(bodies)
        if mean_body > 0 and any(b < mean_body * _EXHAUSTION_SMALL_BODY for b in bodies):
            signals.append("small_body")

    return tuple(signals)


# ── 主入口 ───────────────────────────────────────────────────────────────────


def detect_spike(
    frame: Any,
    *,
    window: int = SPIKE_WINDOW,
) -> SpikeDetection:
    """检测尖峰。``window`` 限制回看的 K 线数量（默认 K8 即时信号窗口）。"""
    bars_all = tuple(getattr(frame, "bars", ()) or ())
    if not bars_all:
        return SpikeDetection(note="无 K 线数据，未检测到尖峰。")

    bars = bars_all[:window] if window and window > 0 else bars_all
    classes = [
        _classify_bar_inline(bars[i], bars[i + 1] if i + 1 < len(bars) else None)
        for i in range(len(bars))
    ]

    indicators = getattr(frame, "indicators", None)
    atr14 = getattr(indicators, "atr14", None) or ()
    atr: float | None = None
    if atr14:
        try:
            candidate = float(atr14[0])
            if candidate > 0:
                atr = candidate
        except (TypeError, ValueError, IndexError):
            atr = None

    # 两个方向各找一条序列，取更长者；并列时取更靠近 K1 者
    best_run: list[Any] = []
    best_gap = 0
    best_dir = "none"
    for target, direction in ((_TREND_BEAR, "bearish"), (_TREND_BULL, "bullish")):
        run, gap = _collect_run(bars, classes, target=target, max_skip=MAX_SKIP_BARS)
        if not run:
            continue
        if len(run) > len(best_run) or (len(run) == len(best_run) and gap < best_gap):
            best_run, best_gap, best_dir = run, gap, direction

    if not best_run:
        return SpikeDetection(note="未检测到连续同向趋势棒，无尖峰。")

    count = len(best_run)
    # 重叠：run 为最新在前，逐对比较
    overlaps = [
        _body_overlap(best_run[i], best_run[i + 1]) for i in range(count - 1)
    ]
    max_overlap = max(overlaps) if overlaps else None

    # ── 分级 ─────────────────────────────────────────────────────────────────
    if count == 1:
        ratio = _range_atr_ratio(best_run[0], atr)
        if ratio is not None and ratio >= SPIKE_CANDIDATE_RANGE_ATR:
            grade = "candidate"
        else:
            grade = "none"
    elif max_overlap is not None and max_overlap >= SPIKE_OVERLAP_ROUTABLE:
        grade = "none"
    elif count >= SPIKE_STRONG_BARS:
        grade = "strong"
    elif count >= SPIKE_STANDARD_MIN_BARS:
        grade = "standard" if (max_overlap or 0.0) < SPIKE_OVERLAP_STANDARD else "minimum"
    else:
        grade = "minimum"

    routable = grade in ("minimum", "standard", "strong")

    # 衰竭信号需要时间正序
    chrono = list(reversed(best_run))
    signals = list(_exhaustion_signals(chrono, best_dir))
    # 序列之后（更靠近 K1）若紧跟反向趋势棒，补记
    if best_gap >= 1:
        skipped = bars[:best_gap]
        for bar in skipped:
            cls = _classify_bar_inline(bar, None)
            if (best_dir == "bearish" and cls == _TREND_BULL) or (
                best_dir == "bullish" and cls == _TREND_BEAR
            ):
                if "reverse_bar" not in signals:
                    signals.append("reverse_bar")
                break
    signals_t = tuple(signals)

    if signals_t:
        climax = "triggered"
    elif grade == "strong":
        climax = "warning"
    else:
        climax = "none"

    seqs = tuple(sorted(int(getattr(b, "seq", 0)) for b in best_run))
    dir_zh = {"bearish": "下跌", "bullish": "上涨", "none": ""}[best_dir]

    if grade == "candidate":
        note = (
            f"检测到{dir_zh}弱尖峰候选：仅 1 根超大突破棒"
            f"（range/ATR={_range_atr_ratio(best_run[0], atr) or 0:.2f}）。"
            f"框架规定此情形**不得输出 cycle_position=spike**，只记 spike_candidate 且禁止追单，"
            f"须等第二根趋势棒确认。"
        )
    elif grade == "none":
        if count >= 2 and max_overlap is not None:
            note = (
                f"{dir_zh}方向有 {count} 根连续趋势棒，但实体重叠 {max_overlap * 100:.0f}% "
                f"≥{SPIKE_OVERLAP_ROUTABLE * 100:.0f}%，不构成尖峰（属普通趋势）。"
            )
        else:
            note = "未检测到满足门槛的尖峰结构。"
    else:
        grade_zh = {"minimum": "最低可路由尖峰", "standard": "标准尖峰", "strong": "强尖峰"}[grade]
        note = (
            f"检测到{dir_zh}{grade_zh}：{count} 根连续趋势棒"
            f"（K{seqs[-1]}–K{seqs[0]}，时间正序），"
            f"实体最大重叠 {max_overlap * 100:.1f}%"
            if max_overlap is not None
            else f"检测到{dir_zh}{grade_zh}：{count} 根连续趋势棒"
        )
        note += f"，判定为{grade_zh}。"
        if best_gap:
            note += f" 序列最新一根为 K{seqs[0]}，与 K1 相隔 {best_gap} 根。"
        if climax == "triggered":
            note += f" ⚠️ 衰竭信号 {list(signals_t)} → climax_risk=triggered，禁止追单。"
        elif climax == "warning":
            note += " ⚠️ 根数达加强警告阈值 → climax_risk=warning，追单需谨慎。"

    return SpikeDetection(
        grade=grade,
        direction=best_dir,
        bar_count=count,
        seqs=seqs,
        max_body_overlap=max_overlap,
        gap_to_k1=best_gap,
        routable=routable,
        climax_risk=climax,
        exhaustion_signals=signals_t,
        note=note,
    )


# ── 一致性检查（告警式，不产生校验失败） ──────────────────────────────────────


def check_spike_consistency(
    stage1_json: dict[str, Any],
    frame: Any,
    *,
    window: int = SPIKE_WINDOW,
) -> list[str]:
    """比对模型 ``cycle_position`` 与尖峰量化证据，返回**告警**列表。

    设计原则与 ``cycle_features.check_cycle_consistency`` 一致：**只报告分歧，
    不判定失败**。``cycle_position`` 是阶段一不可变字段（retry_policy.py:28），
    做成硬失败会让模型为过校验而改动它 → 被 ``detect_cheat`` 判为篡改 →
    整轮分析失败；不改则白耗一次 API 重试。

    但本模块的**证据强度高于**通道分类：spike 判据（连续趋势棒 + 实体重叠）
    不依赖脆弱的枢轴识别，样本充足、无歧义，因此对硬矛盾可明确告警。
    """
    warnings: list[str] = []
    raw_cycle = stage1_json.get("cycle_position")
    if not isinstance(raw_cycle, str) or not raw_cycle.strip():
        return warnings
    cycle = raw_cycle.strip().lower()

    # 以下两种情形不告警：
    #  * extreme_tr —— 依赖模型综合判断（框架:202），程序不据此告警
    #  * unknown    —— 模型主动声明"判断不了"，框架导向 gate_result=wait
    #                  （不交易），此时告警纯属噪声；cycle_features 亦对
    #                  unknown 静默，保持一致。
    if cycle in ("extreme_tr", "unknown"):
        return warnings

    try:
        det = detect_spike(frame, window=window)
    except (TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        return [f"spike_consistency: 无法计算尖峰证据（{type(exc).__name__}: {exc}）"]

    # 1) 模型报 spike，但程序证据不足
    if cycle == "spike":
        if det.routable:
            return warnings
        if det.grade == "candidate":
            warnings.append(
                "spike_consistency: 模型报 spike，但程序仅检出 1 根超大突破棒"
                "（弱尖峰候选）。框架（市场诊断框架.txt:53）规定此情形不得输出 "
                "cycle_position=spike，只记 spike_candidate 且禁止追单，须等第二根确认。"
            )
        else:
            warnings.append(
                "spike_consistency: 模型报 spike，但程序在最近 "
                f"{window} 根内未检出 ≥{SPIKE_MIN_BARS} 根连续同向趋势棒"
                "（或实体重叠 ≥30%）。尖峰需满足「≥2 根连续趋势棒且实体重叠 <30%」。"
            )
        return warnings

    # 2) 模型未报 spike，但程序检出可路由尖峰（尖峰优先于通道/区间）
    if det.routable:
        grade_zh = {"minimum": "最低可路由", "standard": "标准", "strong": "强"}[det.grade]
        warnings.append(
            f"spike_consistency: 模型报 {cycle}，但程序检出{grade_zh}尖峰"
            f"（{det.bar_count} 根连续{'下跌' if det.direction == 'bearish' else '上涨'}趋势棒 "
            f"K{det.seqs[-1]}–K{det.seqs[0]}，实体最大重叠 "
            f"{(det.max_body_overlap or 0) * 100:.1f}%）。"
            "框架要求尖峰优先看即时信号窗口 K1–K8；若末端确为尖峰，"
            "cycle_position 应为 spike（长程通道背景可写入 htf_context）。"
        )
    return warnings
