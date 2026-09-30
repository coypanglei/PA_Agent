"""周期量化特征（program-side cycle quantification）.

把 ``prompt_engineering/市场诊断框架.txt`` 第一层里**只能靠模型目测**的两项判据
变成确定性计算，作为**证据**注入阶段一 prompt（不是判决）：

  1. 波段序列计数（HH+HL / LL+LH 连续组数）
     —— 框架用它区分 ``broad_channel``（≥3 组）与 ``trending_tr``（不足 3 组）。
  2. 回撤深度（回撤幅度 / 推进幅度）
     —— 框架声明的**唯一主分类依据**：<30% tight / 30–50% normal / 50–78.6% broad，
        并明确「斜率、绝对跳动数、通道宽度只作辅助描述，不得覆盖回撤百分比」。
  3. 通道线可画性（双轨线性回归的平行性 + 拟合优度）
     —— 把「趋势线画不稳定」这句定性描述变成可复现判据。

为什么需要这个模块
------------------
框架把回撤深度定为主分类依据，而 ``decision_nodes._find_swings`` **只返回价格、
不返回索引**，因此既无法数波段组数，也无法算出回撤比。结果是整个周期分类里
最关键的一项判据完全没有程序兜底。

设计约束
--------
* ``bars`` 是**最新在前**（index 0 = 最新），与 ``KlineFrame`` 一致。
* 返回的 ``pivots`` 是**时间正序**（最旧 → 最新），因为波段/组数推理有方向性；
  每个 ``SwingPoint`` 同时携带 ``idx``（bars 下标）与 ``seq``（K 线序号）。
* **绝不输出 ``extreme_tr``**：市场诊断框架.txt:202 规定它依赖模型综合判断、
  不设硬性量化门槛；``decision_nodes.py:573`` 亦注明程序必须不硬判。
  本模块只给证据与倾向，最终 ``cycle_position`` 仍由模型裁定。
* 不使用裸 ``except``：只捕获可预期的数据异常类型。
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any, Sequence

# ── 框架阈值（市场诊断框架.txt:245 统一判定树） ────────────────────────────────

#: 回撤 < 30% → 窄/紧凑通道
TIGHT_MAX: float = 0.30
#: 回撤 30%~50% → 常规通道
NORMAL_MAX: float = 0.50
#: 回撤 50%~78.6% → 宽通道/台阶；≥78.6% → 区间
BROAD_MAX: float = 0.786

#: 通道确认所需的波段组数（框架: 达到 3 组以上且可画出平行趋势线才进入回撤深度判断）
MIN_CHANNEL_GROUPS: int = 3
#: 通道候选所需的最低波段组数（框架第一步: 至少 2 组以上）
MIN_CANDIDATE_GROUPS: int = 2

#: 默认枢轴反转阈值（ATR 倍数）
DEFAULT_K: float = 0.5
#: 默认分析窗口（框架: K40-K1 近期结构窗口是交易决策主窗口）
DEFAULT_WINDOW: int = 40
#: 低于此枢轴数则不出倾向（100 根里 2-bar 枢轴通常仅 3~5 个 H/L，样本天然稀疏）
MIN_PIVOTS: int = 4

#: 通道线拟合：平行性阈值与拟合优度阈值
PARALLEL_SLOPE_TOL: float = 0.30
#: 拟合优度门槛。0.85 是按合成理想数据拍的，真实 A 股日线 R² 中位仅 0.85、
#: 仅 6/11 达标（min=0.09），会把一半真实通道判为"不可画线"。真实 K 线带噪声，
#: 校准后取 0.70（见 tools/validate_cycle_features_qmt.py 的实测分布）。
R2_THRESHOLD: float = 0.70

_BAND_TO_CYCLE: dict[str, str] = {
    "tight": "tight_channel",
    "normal": "normal_channel",
    "broad": "broad_channel",
    "range": "trading_range",
}


# ── 数据结构 ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SwingPoint:
    """一个波段枢轴。``idx`` 为 bars 下标（最新在前），``seq`` 为 K 线序号。"""

    idx: int
    seq: int
    price: float
    kind: str  # 'H' | 'L'


@dataclass(frozen=True)
class PullbackStats:
    """回撤深度统计。``ratios`` 为各段「回撤/推进」比值。"""

    count: int = 0
    median: float | None = None
    latest: float | None = None
    ratios: tuple[float, ...] = ()


@dataclass(frozen=True)
class SwingLegCount:
    """波段组数统计。"""

    highs: int = 0
    lows: int = 0
    hh_hl_groups: int = 0
    ll_lh_groups: int = 0
    direction: str = "none"  # 'up' | 'down' | 'none'


@dataclass(frozen=True)
class ChannelFit:
    """通道线拟合结果。``None`` 表示样本不足无法拟合。"""

    r2_high: float | None = None
    r2_low: float | None = None
    slope_diff_rel: float | None = None
    parallel: bool = False
    drawable: bool = False


@dataclass(frozen=True)
class CycleFeatures:
    """周期量化特征汇总（注入 prompt 的证据集合）。"""

    band: str | None = None
    suggested_cycle: str | None = None
    confidence: float = 0.0
    note: str = ""
    pivots: tuple[SwingPoint, ...] = ()
    legs: SwingLegCount = field(default_factory=SwingLegCount)
    pullback: PullbackStats = field(default_factory=PullbackStats)
    fit: ChannelFit = field(default_factory=ChannelFit)
    #: 判定树第二步是否通过（组数 ≥3 且可画平行线）——通道类型输出的前置闸门
    channel_confirmed: bool = False


# ── 线性回归（不引入 scipy 依赖） ─────────────────────────────────────────────


def _linreg(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """最小二乘拟合，返回 ``(slope, r2)``；退化输入返回 ``(0.0, 0.0)``。"""
    n = len(points)
    if n < 2:
        return 0.0, 0.0
    xs = [float(x) for x, _ in points]
    ys = [float(y) for _, y in points]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    if sxx <= 0.0:
        return 0.0, 0.0
    sxy = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    if ss_tot <= 0.0:
        # 完全水平：拟合完美（无残差可解释）
        return slope, 1.0
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    r2 = max(0.0, min(1.0, 1.0 - ss_res / ss_tot))
    return slope, r2


# ── 枢轴识别 ─────────────────────────────────────────────────────────────────


def _raw_pivots(bars: Sequence[Any]) -> list[SwingPoint]:
    """2-bar 枢轴检测，返回**时间正序**枢轴（``bars`` 最新在前）。"""
    n = len(bars)
    if n < 5:
        return []

    chrono = list(reversed(bars))  # 时间正序
    found: list[SwingPoint] = []

    for j in range(2, len(chrono) - 2):
        cur = chrono[j]
        try:
            h = max(float(cur.high), float(cur.low))
            lo = min(float(cur.high), float(cur.low))
            neigh = [chrono[j + d] for d in (-2, -1, 1, 2)]
            highs = [max(float(b.high), float(b.low)) for b in neigh]
            lows = [min(float(b.high), float(b.low)) for b in neigh]
        except (TypeError, ValueError, AttributeError):
            continue

        idx = n - 1 - j  # 映射回 bars 下标
        try:
            seq = int(getattr(bars[idx], "seq", idx))
        except (TypeError, ValueError):
            seq = idx

        if all(h > other for other in highs):
            found.append(SwingPoint(idx=idx, seq=seq, price=h, kind="H"))
        elif all(lo < other for other in lows):
            found.append(SwingPoint(idx=idx, seq=seq, price=lo, kind="L"))

    return found


def find_swing_points(
    bars: Sequence[Any],
    *,
    atr: float | None = None,
    k: float = DEFAULT_K,
) -> list[SwingPoint]:
    """返回**时间正序**的波段枢轴，用 ``k * atr`` 过滤噪声反转。

    与 ``decision_nodes._find_swings`` 的区别：返回带 ``idx``/``seq`` 的结构化枢轴，
    使波段计数与回撤比可算；并且是 ATR 自适应阈值而非固定根数。
    """
    raw = _raw_pivots(bars)
    if not raw:
        return []

    threshold = 0.0
    if atr is not None:
        try:
            atr_val = float(atr)
            if not math.isnan(atr_val) and atr_val > 0:
                threshold = abs(float(k)) * atr_val
        except (TypeError, ValueError):
            threshold = 0.0

    kept: list[SwingPoint] = []
    for p in raw:
        if not kept:
            kept.append(p)
            continue
        last = kept[-1]
        if p.kind == last.kind:
            # 同类型枢轴：保留更极端者
            more_extreme = (p.kind == "H" and p.price > last.price) or (
                p.kind == "L" and p.price < last.price
            )
            if more_extreme:
                kept[-1] = p
            continue
        if abs(p.price - last.price) >= threshold:
            kept.append(p)
        # 反向但幅度不足 → 视为噪声，丢弃

    return kept


# ── 回撤深度 ─────────────────────────────────────────────────────────────────


def segment_pullback_depths(pivots: Sequence[SwingPoint]) -> PullbackStats:
    """按枢轴三元组计算「回撤/推进」比。

    每两个相邻枢轴构成一条腿，相邻两腿必然一推进一回撤；取较短者为回撤、
    较长者为推进。方向无关，因此上涨/下跌通道对称。
    """
    ratios: list[float] = []
    for i in range(1, len(pivots) - 1):
        a, b, c = pivots[i - 1], pivots[i], pivots[i + 1]
        leg1 = b.price - a.price
        leg2 = c.price - b.price
        if leg1 == 0.0 or leg2 == 0.0:
            continue
        impulse = max(abs(leg1), abs(leg2))
        pullback = min(abs(leg1), abs(leg2))
        if impulse > 0.0:
            ratios.append(pullback / impulse)

    if not ratios:
        return PullbackStats()
    return PullbackStats(
        count=len(ratios),
        median=statistics.median(ratios),
        latest=ratios[-1],
        ratios=tuple(ratios),
    )


def classify_pullback_band(ratio: float | None) -> str | None:
    """按框架阈值把回撤比映射为区间带：tight / normal / broad / range。"""
    if ratio is None:
        return None
    try:
        value = float(ratio)
    except (TypeError, ValueError):
        return None
    if math.isnan(value):
        return None
    if value < TIGHT_MAX:
        return "tight"
    if value < NORMAL_MAX:
        return "normal"
    if value < BROAD_MAX:
        return "broad"
    return "range"


# ── 波段组数 ─────────────────────────────────────────────────────────────────


def _longest_up_run(values: Sequence[float]) -> int:
    """最长连续递增段长度（HH 或 HL 的组数）。"""
    best = 0
    run = 0
    for a, b in zip(values, values[1:]):
        if b > a:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def _longest_down_run(values: Sequence[float]) -> int:
    """最长连续递减段长度（LL 或 LH 的组数）。"""
    best = 0
    run = 0
    for a, b in zip(values, values[1:]):
        if b < a:
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def _net_direction(highs: Sequence[float], lows: Sequence[float]) -> str:
    """按首尾枢轴净变化判定方向偏好。

    ⚠️ 不能用「最长连续段」判方向（真实 300750 回归教训）：
    整体下跌 449→295 的窗口里，中段存在一段反弹（378.6→389.6→402.4→408.6），
    最长段算法把它算成 HH+HL 3 组 > LL+LH 2 组，于是报出 direction="up"，
    与真实趋势相反。方向必须反映**整体**走势，而非局部最强的一段。

    规则：
      * 高点与低点净变化同向 → 该方向（up / down）
      * 两者背离（高点抬高而低点降低 = 扩张形态）→ none
      * 任一侧枢轴不足 2 个 → none
    """
    if len(highs) < 2 or len(lows) < 2:
        return "none"
    high_delta = highs[-1] - highs[0]
    low_delta = lows[-1] - lows[0]
    if high_delta > 0 and low_delta > 0:
        return "up"
    if high_delta < 0 and low_delta < 0:
        return "down"
    return "none"


def count_swing_legs(pivots: Sequence[SwingPoint]) -> SwingLegCount:
    """统计 HH+HL / LL+LH 的**最长连续**组数（框架: ≥3 组才可确认通道）。

    组数取最长连续段：真实 A 股数据里波段序列常在中途被打断，
    从开头计数会在首对不满足时直接返回 0，丢掉后面完整的通道结构。

    但 ``direction`` **不取最长段**，而按首尾枢轴净变化判定——两者用途不同：
    组数回答「结构是否够格当通道」，方向回答「整体往哪走」。详见
    :func:`_net_direction`。
    """
    highs = [p.price for p in pivots if p.kind == "H"]
    lows = [p.price for p in pivots if p.kind == "L"]

    # HH+HL 需同时成立，故取两者较短的一段
    hh_hl = min(_longest_up_run(highs), _longest_up_run(lows))
    ll_lh = min(_longest_down_run(lows), _longest_down_run(highs))

    return SwingLegCount(
        highs=len(highs),
        lows=len(lows),
        hh_hl_groups=hh_hl,
        ll_lh_groups=ll_lh,
        direction=_net_direction(highs, lows),
    )


# ── 通道线可画性 ─────────────────────────────────────────────────────────────


def fit_channel_lines(pivots: Sequence[SwingPoint]) -> ChannelFit:
    """对高点、低点序列各做线性回归，检验能否画出平行通道线。"""
    highs = [(float(p.idx), float(p.price)) for p in pivots if p.kind == "H"]
    lows = [(float(p.idx), float(p.price)) for p in pivots if p.kind == "L"]

    if len(highs) < 3 or len(lows) < 3:
        return ChannelFit()

    slope_h, r2_h = _linreg(highs)
    slope_l, r2_l = _linreg(lows)

    denom = max(abs(slope_h), abs(slope_l), 1e-9)
    slope_diff_rel = abs(slope_h - slope_l) / denom
    parallel = slope_diff_rel < PARALLEL_SLOPE_TOL
    drawable = parallel and r2_h > R2_THRESHOLD and r2_l > R2_THRESHOLD

    return ChannelFit(
        r2_high=r2_h,
        r2_low=r2_l,
        slope_diff_rel=slope_diff_rel,
        parallel=parallel,
        drawable=drawable,
    )


# ── 汇总 ─────────────────────────────────────────────────────────────────────


def _resolve_atr(frame: Any) -> float | None:
    """取最新 ATR 作为枢轴阈值基准；不可用时返回 ``None``（等价于不过滤）。"""
    indicators = getattr(frame, "indicators", None)
    atr14 = getattr(indicators, "atr14", None) or ()
    if not atr14:
        return None
    try:
        value = float(atr14[0])
    except (TypeError, ValueError, IndexError):
        return None
    if math.isnan(value) or value <= 0.0:
        return None
    return value


def _confidence(
    stats: PullbackStats,
    pivot_count: int,
    fit: ChannelFit,
) -> float:
    """0~1 置信度：回撤一致性 + 枢轴充足度 + 通道拟合质量。"""
    if stats.count == 0 or stats.median is None:
        return 0.0

    ratios = stats.ratios
    mean = sum(ratios) / len(ratios)
    if mean > 0 and len(ratios) > 1:
        cv = statistics.pstdev(ratios) / mean
        consistency = max(0.0, min(1.0, 1.0 - cv))
    else:
        consistency = 1.0

    evidence = min(1.0, pivot_count / 8.0)
    if fit.drawable:
        fit_score = 1.0
    elif fit.parallel:
        fit_score = 0.5
    else:
        fit_score = 0.0

    return round(0.5 * consistency + 0.3 * evidence + 0.2 * fit_score, 2)


def classify_cycle_state(
    legs: SwingLegCount,
    band: str | None,
    fit: ChannelFit,
) -> str | None:
    """按框架统一判定树输出周期状态（回撤带**不单独决定**通道类型）。

    框架判定树（市场诊断框架.txt:245）的闸门顺序：

      第二步（通道态）：波段序列 ≥3 组 **且** 可画出平行趋势线？
        是 → 才按回撤深度细分 tight / normal / broad
        否（仅 2 组，或趋势线画不稳定）→ trending_tr
      第三步（区间态）：组数 <2 → trading_range

    真实数据回归教训：14 个 A 股样本里仅 1 个达到 3 组波段。若让回撤深度
    绕过闸门直接决定类型，会把 8 个样本误报为 broad_channel——这正是
    「HH+HL 结构本身不足以否定区间属性」的反向错误。
    """
    groups = max(legs.hh_hl_groups, legs.ll_lh_groups)

    # 回撤 ≥78.6% → 区间，即使结构与可画线都满足通道条件
    if band == "range":
        return "trading_range"

    if groups >= MIN_CHANNEL_GROUPS and fit.drawable:
        return _BAND_TO_CYCLE.get(band) if band else None

    # 组数不足：2 组及以上 → 趋势型区间；<2 组 → 普通区间
    if groups >= MIN_CANDIDATE_GROUPS:
        return "trending_tr"
    return "trading_range"


def compute_cycle_features(
    frame: Any,
    *,
    window: int = DEFAULT_WINDOW,
    k: float = DEFAULT_K,
    min_pivots: int = MIN_PIVOTS,
) -> CycleFeatures:
    """计算周期量化特征。``window`` 限制回看的 K 线数量（默认 K40-K1）。"""
    bars = tuple(getattr(frame, "bars", ()) or ())
    if window and window > 0:
        bars = bars[:window]

    pivots = tuple(find_swing_points(bars, atr=_resolve_atr(frame), k=k))
    legs = count_swing_legs(pivots)
    fit = fit_channel_lines(pivots)

    if len(pivots) < min_pivots:
        return CycleFeatures(
            band=None,
            suggested_cycle=None,
            confidence=0.0,
            note=(
                f"枢轴仅 {len(pivots)} 个（需 ≥{min_pivots}），"
                "样本不足，周期分类请依赖 K 线结构与背景评估。"
            ),
            pivots=pivots,
            legs=legs,
            pullback=PullbackStats(),
            fit=fit,
            channel_confirmed=False,
        )

    stats = segment_pullback_depths(pivots)
    band = classify_pullback_band(stats.median)
    suggested = classify_cycle_state(legs, band, fit)
    confidence = _confidence(stats, len(pivots), fit)
    channel_confirmed = suggested in ("tight_channel", "normal_channel", "broad_channel")

    if stats.median is not None:
        note = (
            f"回撤中位数 {stats.median * 100:.1f}%（{stats.count} 段），"
            f"最近一段 {stats.latest * 100:.1f}%，"
            f"HH+HL {legs.hh_hl_groups} 组 / LL+LH {legs.ll_lh_groups} 组。"
        )
        if not channel_confirmed:
            note += (
                f" 判定树闸门未通过（需 ≥{MIN_CHANNEL_GROUPS} 组且可画平行线；"
                f"实际 {max(legs.hh_hl_groups, legs.ll_lh_groups)} 组、"
                f"可画线={fit.drawable}），故不按回撤深度输出通道类型。"
            )
    else:
        note = "回撤样本不足，无法给出量化倾向。"

    return CycleFeatures(
        band=band,
        suggested_cycle=suggested,
        confidence=confidence,
        note=note,
        pivots=pivots,
        legs=legs,
        pullback=stats,
        fit=fit,
        channel_confirmed=channel_confirmed,
    )


# ── 一致性检查（告警式，不产生校验失败） ──────────────────────────────────────


def check_cycle_consistency(
    stage1_json: dict[str, Any],
    frame: Any,
    *,
    window: int = DEFAULT_WINDOW,
    k: float = DEFAULT_K,
) -> list[str]:
    """比对模型输出的 ``cycle_position`` 与程序量化证据，返回**告警**列表。

    设计原则（重要）
    ----------------
    本函数**只报告分歧，不判定失败**，原因有三：

    1. ``cycle_position`` 是阶段一不可变字段（retry_policy.py:28）。若把它做成
       硬校验失败，模型为过校验而改动它，会被 ``detect_cheat`` 判为「篡改不可变
       字段」→ 整轮分析失败；不改则白耗一次 API 重试。
    2. 框架明确规定 ``extreme_tr`` 依赖模型综合判断、程序不设硬性门槛
       （市场诊断框架.txt:202），量化证据不应推翻模型的定性裁定。
    3. 真实 A 股数据实测：40 根窗口内仅 1/12 满足「3 组波段」通道门槛，
       程序证据本身样本稀疏，不宜作为判决依据。

    因此调用方应把返回内容写日志/调试面板，供人工复核与后续校准。

    只检查**明确矛盾**，不检查"证据不足"：
      * 模型报通道类型，但闸门未通过（组数不足或不可画线）
      * 模型报 tight/normal/broad，但回撤带与程序计算明显不符
      * 模型报 spike，但程序未识别到尖峰级连续趋势棒（交由模型判断，仅提示）
    """
    warnings: list[str] = []
    raw_cycle = stage1_json.get("cycle_position")
    if not isinstance(raw_cycle, str) or not raw_cycle.strip():
        return warnings
    cycle = raw_cycle.strip().lower()

    try:
        features = compute_cycle_features(frame, window=window, k=k)
    except (TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        return [f"cycle_consistency: 无法计算量化证据（{type(exc).__name__}: {exc}）"]

    if features.suggested_cycle is None:
        return warnings  # 证据不足 → 不产生告警

    channel_types = ("tight_channel", "normal_channel", "broad_channel")

    # 1) 模型报通道，但判定树闸门未通过
    if cycle in channel_types and not features.channel_confirmed:
        groups = max(features.legs.hh_hl_groups, features.legs.ll_lh_groups)
        warnings.append(
            f"cycle_consistency: 模型报 {cycle}，但判定树闸门未通过"
            f"（波段 {groups} 组 < {MIN_CHANNEL_GROUPS} 或可画线={features.fit.drawable}）；"
            f"程序倾向 {features.suggested_cycle}。"
            f"框架要求 ≥{MIN_CHANNEL_GROUPS} 组且可画平行线才可确认通道。"
        )
        return warnings

    # 2) 双方都是通道类型但档位不同
    if cycle in channel_types and features.suggested_cycle in channel_types:
        if cycle != features.suggested_cycle:
            median_pct = (
                f"{features.pullback.median * 100:.1f}%"
                if features.pullback.median is not None
                else "N/A"
            )
            warnings.append(
                f"cycle_consistency: 模型报 {cycle}，程序按回撤中位数 {median_pct} "
                f"倾向 {features.suggested_cycle}。请复核回撤深度估算。"
            )
        return warnings

    # 3) 模型报通道 vs 程序报区间态（方向性矛盾）
    if cycle in channel_types and features.suggested_cycle in ("trending_tr", "trading_range"):
        median_pct = (
            f"{features.pullback.median * 100:.1f}%"
            if features.pullback.median is not None
            else "N/A"
        )
        warnings.append(
            f"cycle_consistency: 模型报通道 {cycle}，但程序倾向 {features.suggested_cycle}"
            f"（回撤中位数 {median_pct}，波段 "
            f"{max(features.legs.hh_hl_groups, features.legs.ll_lh_groups)} 组，"
            f"可画线={features.fit.drawable}）。"
        )
        return warnings

    # 4) 模型报区间态，但程序证据强指向通道（提示，不否定）
    if cycle in ("trending_tr", "trading_range") and features.channel_confirmed:
        median_pct = (
            f"{features.pullback.median * 100:.1f}%"
            if features.pullback.median is not None
            else "N/A"
        )
        warnings.append(
            f"cycle_consistency: 模型报 {cycle}，但程序判定树闸门已通过"
            f"（波段 {max(features.legs.hh_hl_groups, features.legs.ll_lh_groups)} 组、"
            f"可画线=True、回撤中位数 {median_pct}）。"
            f"程序倾向 {features.suggested_cycle}。"
        )
        return warnings

    return warnings


# ── Prompt 渲染 ──────────────────────────────────────────────────────────────

def render_cycle_features(features: CycleFeatures) -> str:
    """渲染为可注入阶段一 user prompt 的文本块。"""
    lines = ["## 周期量化特征（程序预计算，仅作客观辅助；不替代周期判断）"]

    if features.pivots:
        seq_desc = " → ".join(
            f"{p.kind}{p.price:.4f}(K{p.seq})" for p in features.pivots
        )
        lines.append(f"波段序列（ATR阈值过滤，时间正序）：{seq_desc}")
    else:
        lines.append("波段序列：未识别到有效枢轴。")

    legs = features.legs
    groups = max(legs.hh_hl_groups, legs.ll_lh_groups)
    lines.append(
        f"波段组数：HH+HL {legs.hh_hl_groups} 组，LL+LH {legs.ll_lh_groups} 组"
        f"（框架要求 ≥{MIN_CHANNEL_GROUPS} 组且可画平行线才可确认通道），"
        f"方向偏好 {legs.direction}。"
    )

    stats = features.pullback
    if stats.median is not None:
        lines.append(
            f"回撤：中位数 {stats.median * 100:.1f}%（{stats.count} 段），"
            f"最近 {stats.latest * 100:.1f}%。"
            f"框架阈值：<30% 窄通道 / 30–50% 常规通道 / 50–78.6% 宽通道 / ≥78.6% 区间。"
        )
    else:
        lines.append("回撤：样本不足，无法计算。")

    fit = features.fit
    if fit.r2_high is not None:
        lines.append(
            f"通道线拟合：R²={fit.r2_high:.2f}(高轨) / {fit.r2_low:.2f}(低轨)，"
            f"斜率差 {fit.slope_diff_rel * 100:.0f}%，"
            f"{'可画平行通道线' if fit.drawable else '不足以画出平行通道线'}。"
        )
    else:
        lines.append("通道线拟合：枢轴不足，无法拟合。")

    lines.append(
        f"判定树闸门：{'通过（可进入回撤深度细分）' if features.channel_confirmed else '未通过（不按回撤深度输出通道类型）'}。"
    )
    lines.append(f"程序倾向：{features.suggested_cycle or '证据不足，不给倾向'}"
                 f"（置信 {features.confidence:.2f}）")
    lines.append(f"说明：{features.note}")
    lines.append(
        "⚠️ 本区块仅为量化证据。extreme_tr 依赖综合判断，程序不设硬性门槛；"
        "最终 cycle_position 由你裁定。"
    )

    return "\n".join(lines)
