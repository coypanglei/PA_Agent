"""Compact PA formula card for Stage 2.

Reuses program features (H/L count, barbwire, measured move, EMA gap / 20GB,
Always-In side, cycle pullback band) so the model reads numbers instead of
re-deriving them from long playbooks.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from pa_agent.ai.cycle_features import compute_cycle_features
from pa_agent.ai.kline_features import compute_kline_geometry_features
from pa_agent.ai.market_features import SimpleMarketFeatures, compute_simple_market_features
from pa_agent.data.base import KlineFrame

_ALWAYS_IN_WINDOW = 8
_ALWAYS_IN_MIN_SIDE = 6
_TWENTY_GB = 20


@dataclass(frozen=True)
class PaFormulaSnapshot:
    ema_gap_count: int
    twenty_gb: bool
    always_in: str  # ail | ais | mixed | unknown
    barbwire_candidate: bool
    barbwire_score: float
    bull_candidate: str
    bear_candidate: str
    bull_count: int
    bear_count: int
    mm_as_tp_ok: bool
    breakout_quality: str
    measured_move_lines: tuple[str, ...]
    pullback_band: str | None
    suggested_cycle: str | None


def compute_pa_formula_snapshot(frame: KlineFrame) -> PaFormulaSnapshot:
    """Build the formula snapshot from one newest-first frame."""
    market = compute_simple_market_features(frame)
    gap = _newest_ema_gap_count(frame)
    band, cycle = _cycle_hints(frame)
    return PaFormulaSnapshot(
        ema_gap_count=gap,
        twenty_gb=gap >= _TWENTY_GB,
        always_in=_always_in(frame),
        barbwire_candidate=market.barbwire_candidate,
        barbwire_score=market.barbwire_score,
        bull_candidate=market.hl_count.bull_candidate,
        bear_candidate=market.hl_count.bear_candidate,
        bull_count=market.hl_count.bull_count,
        bear_count=market.hl_count.bear_count,
        mm_as_tp_ok=market.mm_as_tp_ok,
        breakout_quality=market.breakout_quality,
        measured_move_lines=_mm_lines(market),
        pullback_band=band,
        suggested_cycle=cycle,
    )


def render_stage1_diagnosis_card() -> str:
    """Short Stage-1 rules that replace ``市场诊断框架.txt``.

    Pullback bands, swing groups, and spike grades are already computed and
    injected beside the K-line table. This card only keeps the decision tree.
    """
    return """## 市场诊断判定卡（替代《市场诊断框架》长文；数字以程序周期块、尖峰块为准，禁止重算）

阶段一只做诊断，不写具体入场价、止损、止盈。按三层顺序：周期位置 → 背景 → K10–K1 信号质量。

### 窗口（硬切分）
- 长程 K{n}–K41 → `htf_context`。背景不得否决近期 `direction`；冲突时近期为主，背景只写风险。
- 近期 K40–K1 → `cycle_position`、`direction`、通道/区间。
- 即时 K8–K1 → Always In、惯性、近端尖峰。
- 信号 K10–K1 → 信号棒质量（不下单）。
- `bar_by_bar_summary` 覆盖 K5–K1，窗口够 5 根时恰好 5 条。

### 周期判定树（唯一入口；回撤百分比优先于斜率、宽度、跳动数）
1. 有序 HH+HL 或 LL+LH **≥3 组且可画平行线** → 按回撤中位数：<30% `tight_channel`，30–50% `normal_channel`，50–78.6% `broad_channel`。
2. 只有 2 组，或线画不稳 → `trending_tr`（不得在仅 2 组时写成 broad_channel）。
3. 序列不足 → 边界清晰且 EMA 近水平：`trading_range`；方向完全丧失、任意入场期望为负：`extreme_tr`。`extreme_tr` 无硬门槛，宁可用 `trading_range`，不要把普通区间误判成极端。
4. 最新波段出现反向结构（涨势里出 LL，跌势里出 HH）→ 重新评估是否已变成区间。
5. 边界模糊时用 `alternative_cycle_position` 记第二可能；主状态不被备选覆盖，除非最新 K 线已确认转换。

### 尖峰（看 K8–K1，与上表不是竞争关系）
- 1 根超大突破棒：只记候选，**不得** `cycle_position=spike`。
- ≥2 根连续趋势棒且实体重叠 <30%：可标 `spike`，只允许顺势，禁止追高潮。
- 3–5 根且重叠 <20%：标准尖峰。6 根以上，或出现长影/小实体/反向棒：高潮风险，禁止追单。
- 末端确为可路由尖峰时，`cycle_position=spike`，长程通道/区间写入 `htf_context` 和 `alternative_cycle_position`，并在 §1.2 写明两个窗口的差异。

### 各状态只保留一条做法
- spike：不追正在走的高潮；等旗形顺向，不逆势。
- tight/normal：只顺通道方向做回撤。
- broad / trending_tr：只顺主方向；突破后等回测，禁止对侧刮头皮，区间中部不先入。
- trading_range：只在顺方向的边界等待；neutral 倾向观察。
- extreme_tr：最好不交易。
- 状态转换期减少动作；信号不清就维持当前判断，不要提前猜转换。
""".strip()


def render_bar_signal_card() -> str:
    """Short rules that replace ``文件16-K线信号识别.txt``.

    Bar type, ii/iii, ioi, micro doubles, and EMA gaps are already columns
    on the geometry table.
    """
    return """## K线信号卡（替代《文件16》；「类型」列就是分类结果，禁止改写）

几何表已按固定优先级分类：内包/外包优先于十字星和趋势棒。

| 列 | 含义 |
|----|------|
| 类型 inside | 高不超过前高、低不低于前低 |
| outside_bull / outside_bear | 外包向上（OU）/ 外包向下（OD） |
| trend_bull / trend_bear | 实体够大且收盘靠近极点 |
| doji | 实体比 ≤ 0.25 |
| ii/iii、ioi | 连续内包，或内包-外包-内包 |
| 微双 MDB/MDT | 相邻低点或高点接近（约 0.02×ATR） |
| 缺口 bull_gap/bear_gap | 整根在 EMA 一侧，不是开盘跳空 |
| EMA缺口数 ≥ 20 | 20GB |
| 后续 yes/failed/pending | 后面 1–2 根有没有同向跟随 |

用法：
- 好信号棒：顺向趋势棒，收盘位置靠近极点（多 ≥0.65，空 ≤0.35），实体不过分巨大。十字星、长影、收在中间 = 差信号。
- 入场棒必须出现在信号棒之后，并且突破信号棒极点；「后续=failed」则该信号失效。
- ii/iii/ioi 只表示波动收缩，不决定方向；突破方向跟背景。
- 铁丝网或区间中部的外包、内包、微双顶底，默认弱，不能单独当入场。
- 双棒反转：相邻两根反向趋势棒。强趋势里第一次逆势双棒反转多半失败，要等二次入场，不要单独加置信度。
""".strip()


def render_pa_formula_card(snapshot: PaFormulaSnapshot) -> str:
    """Short rule card that replaces Stage 2 strategy .txt files."""
    always = {
        "ail": "AIL（近端多数收在 EMA 上方）",
        "ais": "AIS（近端多数收在 EMA 下方）",
        "mixed": "方向混合（未形成 Always In）",
        "unknown": "EMA 不足，Always In 未知",
    }.get(snapshot.always_in, snapshot.always_in)
    gb = (
        f"是（连续 {snapshot.ema_gap_count} 根未触及 EMA20）"
        if snapshot.twenty_gb
        else f"否（当前缺口游程 {snapshot.ema_gap_count} 根，满 20 才算 20GB）"
    )
    wire = (
        f"是（分数 {snapshot.barbwire_score:.2f}）→ 默认不下单，忽略中部 H/L 与外包突破"
        if snapshot.barbwire_candidate
        else f"否（分数 {snapshot.barbwire_score:.2f}）"
    )
    bull = snapshot.bull_candidate.upper() if snapshot.bull_candidate != "none" else "无"
    bear = snapshot.bear_candidate.upper() if snapshot.bear_candidate != "none" else "无"
    mm_ok = "允许作主要 TP2" if snapshot.mm_as_tp_ok else "不得作为主要 TP 理由"
    band = snapshot.pullback_band or "不足"
    cycle = snapshot.suggested_cycle or "不足"
    mm_body = (
        "\n".join(f"- {line}" for line in snapshot.measured_move_lines)
        if snapshot.measured_move_lines
        else "- 无足够结构"
    )
    return f"""## PA 公式卡（程序已算完；禁止重算 H/L、20GB、铁丝网、MM、回撤分档）

以下数字与「程序结构辅助特征」一致。楔形、MTR、假突破叙事仍由你判断，但不得推翻下列硬规则。

### 已算结果
- Always In：**{always}**
- 20GB：**{gb}**
- 铁丝网：**{wire}**
- 当前回撤腿 H 计数：**{snapshot.bull_count}**（候选 {bull}）；L 计数：**{snapshot.bear_count}**（候选 {bear}）
- 突破质量：**{snapshot.breakout_quality}**；区间高度 MM：**{mm_ok}**
- 回撤分档：**{band}**；程序周期倾向：**{cycle}**（证据，不是你必须照抄的标签）

### 测量移动（等距投影，不是下单理由）
{mm_body}

### 硬规则（替代长 playbook）
1. 铁丝网为真：默认不下单；不要把 H1/H2、内包、外包当入场。
2. Always In 明确时，第一笔逆势反转只诊断、不下单；顺势才评估 H/L。
3. 20GB 为真：无明确反转结构前不逆势；不要因为「已经 20 根」就判定趋势结束。
4. H/L 只用程序计数。候选为 H1/L1 且信号弱、或处于宽通道/区间时，优先等 H2/L2；不得因 H2 提高置信度。
5. `mm_as_tp_ok` 为否时，TP 用近端结构位；MM 只能写在理由里。RR 仍按输出契约，由程序校验。
6. 回撤分档：<30% 窄通道，30–50% 常规，50–78.6% 宽通道，≥78.6% 偏区间。宽通道禁止逆势。
""".strip()


def _newest_ema_gap_count(frame: KlineFrame) -> int:
    if not frame.bars:
        return 0
    rows = compute_kline_geometry_features(frame, limit=1)
    if not rows:
        return 0
    return int(rows[0].ema_gap_count)


def _always_in(frame: KlineFrame) -> str:
    bars = frame.bars
    ema = frame.indicators.ema20
    n = min(_ALWAYS_IN_WINDOW, len(bars), len(ema))
    if n < 4:
        return "unknown"
    above = 0
    below = 0
    usable = 0
    for i in range(n):
        value = float(ema[i])
        if math.isnan(value):
            continue
        usable += 1
        if bars[i].close > value:
            above += 1
        elif bars[i].close < value:
            below += 1
    if usable < 4:
        return "unknown"
    if above >= _ALWAYS_IN_MIN_SIDE:
        return "ail"
    if below >= _ALWAYS_IN_MIN_SIDE:
        return "ais"
    return "mixed"


def _cycle_hints(frame: KlineFrame) -> tuple[str | None, str | None]:
    try:
        features = compute_cycle_features(frame)
    except (TypeError, ValueError, AttributeError, ZeroDivisionError):
        return None, None
    return features.band, features.suggested_cycle


def _mm_lines(market: SimpleMarketFeatures) -> tuple[str, ...]:
    lines: list[str] = []
    for item in market.measured_moves[:3]:
        lines.append(
            f"{item.kind} 高度 {item.height} → 目标 {item.target_price}（{item.reference}）"
        )
    return tuple(lines)
