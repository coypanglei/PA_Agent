"""§9.0P 逆势侧盖帽 — shared program rules for prompts and Stage2 guards."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pa_agent.ai.decision_continuity import is_order_plan, order_direction_sign
from pa_agent.data.base import KlineFrame


@dataclass(frozen=True)
class HtfFilterState:
    timeframe: str
    spike_direction: str
    spike_grade: str
    always_in: str
    short_cap_reason: str | None
    long_cap_reason: str | None


def short_side_9_0p_cap_reason(
    stage1_json: dict,
    frame: KlineFrame,
) -> str | None:
    """15m (or execution TF) cap from Stage1 fields + frame spike detection."""
    cycle = str(stage1_json.get("cycle_position", "") or "").strip().lower()
    spike_stage = str(stage1_json.get("spike_stage") or "").strip().lower()
    if cycle == "spike" and spike_stage not in ("ending", "transitioning"):
        return (
            "cycle_position=spike 且尖峰未结束"
            "（spike_stage 非 ending/transitioning）"
        )

    phase = str(stage1_json.get("market_phase") or "").strip().lower()
    trans_risk = str(stage1_json.get("transition_risk") or "").strip().lower()
    if phase == "transitioning" and trans_risk == "high":
        return "market_phase=transitioning 且 transition_risk=high"

    tc = stage1_json.get("trend_context")
    if isinstance(tc, dict) and tc.get("recent_spike") == "bullish":
        if tc.get("conflict"):
            return "新旧趋势冲突：近端上涨尖峰"
        return "近端上涨尖峰（trend_context）"

    bull_spike = False
    try:
        from pa_agent.ai.spike_detection import detect_spike

        det = detect_spike(frame)
        if det.direction == "bullish" and det.grade in (
            "minimum",
            "standard",
            "strong",
        ):
            bull_spike = True
            return f"程序检出近端上涨尖峰（{det.grade}）"
    except Exception:  # noqa: BLE001
        pass

    climax = str(stage1_json.get("climax_risk") or "none").strip().lower()
    direction = str(stage1_json.get("direction") or "neutral").strip().lower()
    if climax in ("warning", "triggered") and (
        direction == "bullish" or bull_spike or cycle == "spike"
    ):
        return f"climax_risk={climax} 且近端多头/尖峰背景"

    return None


def long_side_9_0p_cap_reason(
    stage1_json: dict,
    frame: KlineFrame,
) -> str | None:
    """Symmetric cap for long-side plans during active bear spike / climax."""
    cycle = str(stage1_json.get("cycle_position", "") or "").strip().lower()
    spike_stage = str(stage1_json.get("spike_stage") or "").strip().lower()
    if cycle == "spike" and spike_stage not in ("ending", "transitioning"):
        return (
            "cycle_position=spike 且尖峰未结束"
            "（下跌尖峰进行中禁止做多）"
        )

    phase = str(stage1_json.get("market_phase") or "").strip().lower()
    trans_risk = str(stage1_json.get("transition_risk") or "").strip().lower()
    if phase == "transitioning" and trans_risk == "high":
        return "market_phase=transitioning 且 transition_risk=high"

    tc = stage1_json.get("trend_context")
    if isinstance(tc, dict) and tc.get("recent_spike") == "bearish":
        if tc.get("conflict"):
            return "新旧趋势冲突：近端下跌尖峰"
        return "近端下跌尖峰（trend_context）"

    try:
        from pa_agent.ai.spike_detection import detect_spike

        det = detect_spike(frame)
        if det.direction == "bearish" and det.grade in (
            "minimum",
            "standard",
            "strong",
        ):
            return f"程序检出近端下跌尖峰（{det.grade}）"
    except Exception:  # noqa: BLE001
        pass

    climax = str(stage1_json.get("climax_risk") or "none").strip().lower()
    direction = str(stage1_json.get("direction") or "neutral").strip().lower()
    if climax in ("warning", "triggered") and (
        direction == "bearish" or cycle == "spike"
    ):
        return f"climax_risk={climax} 且近端空头/尖峰背景"

    return None


def program_htf_filter_state(htf_frame: KlineFrame) -> HtfFilterState:
    """Program-only 1h (filter TF) caps — no LLM."""
    tf = str(getattr(htf_frame, "timeframe", "") or "htf")
    spike_dir = "none"
    spike_grade = "none"
    short_cap: str | None = None
    long_cap: str | None = None
    always_in = "unknown"

    try:
        from pa_agent.ai.spike_detection import detect_spike

        det = detect_spike(htf_frame)
        spike_dir = str(det.direction or "none")
        spike_grade = str(det.grade or "none")
        if det.direction == "bullish" and det.grade in (
            "minimum",
            "standard",
            "strong",
        ):
            short_cap = f"{tf} 程序上涨尖峰（{det.grade}）"
        if det.direction == "bearish" and det.grade in (
            "minimum",
            "standard",
            "strong",
        ):
            long_cap = f"{tf} 程序下跌尖峰（{det.grade}）"
    except Exception:  # noqa: BLE001
        pass

    try:
        from pa_agent.ai.pa_indicators import compute_pa_formula_snapshot

        snap = compute_pa_formula_snapshot(htf_frame)
        always_in = snap.always_in
        if short_cap is None and snap.always_in == "ail":
            short_cap = f"{tf} Always In 多头（程序 AIS/AIL 快照=AIL）"
        if long_cap is None and snap.always_in == "ais":
            long_cap = f"{tf} Always In 空头（程序快照=AIS）"
    except Exception:  # noqa: BLE001
        pass

    return HtfFilterState(
        timeframe=tf,
        spike_direction=spike_dir,
        spike_grade=spike_grade,
        always_in=always_in,
        short_cap_reason=short_cap,
        long_cap_reason=long_cap,
    )


def combined_short_cap_reason(
    stage1_json: dict,
    frame: KlineFrame,
    htf_frame: KlineFrame | None,
) -> str | None:
    reasons: list[str] = []
    r_exec = short_side_9_0p_cap_reason(stage1_json, frame)
    if r_exec:
        reasons.append(r_exec)
    if htf_frame is not None:
        htf = program_htf_filter_state(htf_frame)
        if htf.short_cap_reason:
            reasons.append(htf.short_cap_reason)
    if not reasons:
        return None
    return "；".join(reasons)


def combined_long_cap_reason(
    stage1_json: dict,
    frame: KlineFrame,
    htf_frame: KlineFrame | None,
) -> str | None:
    reasons: list[str] = []
    r_exec = long_side_9_0p_cap_reason(stage1_json, frame)
    if r_exec:
        reasons.append(r_exec)
    if htf_frame is not None:
        htf = program_htf_filter_state(htf_frame)
        if htf.long_cap_reason:
            reasons.append(htf.long_cap_reason)
    if not reasons:
        return None
    return "；".join(reasons)


def cap_violation_for_decision(
    decision: dict,
    stage1_json: dict,
    frame: KlineFrame,
    htf_frame: KlineFrame | None,
    *,
    market_state: dict[str, Any] | None = None,
) -> str | None:
    if not is_order_plan(decision):
        return None
    raw_dir = str(decision.get("order_direction") or "")
    sign = order_direction_sign(raw_dir)
    if sign == 0 and "卖" in raw_dir:
        sign = -1
    elif sign == 0 and "买" in raw_dir:
        sign = 1

    from pa_agent.ai.market_state import MarketStateV1View

    view = MarketStateV1View.from_mapping(market_state)
    if sign < 0:
        if view and "short" not in view.allowed_order_sides:
            cap = view.short_cap_reason or "allowed_order_sides 不含 short"
            return f"§9.0P 逆势侧盖帽（做空禁止）：{cap}"
        if view is None:
            cap = combined_short_cap_reason(stage1_json, frame, htf_frame)
            if cap:
                return f"§9.0P 逆势侧盖帽（做空禁止）：{cap}"
    elif sign > 0:
        if view and "long" not in view.allowed_order_sides:
            cap = view.long_cap_reason or "allowed_order_sides 不含 long"
            return f"§9.0P 逆势侧盖帽（做多禁止）：{cap}"
        if view is None:
            cap = combined_long_cap_reason(stage1_json, frame, htf_frame)
            if cap:
                return f"§9.0P 逆势侧盖帽（做多禁止）：{cap}"
    return None


def render_htf_filter_prompt_block(htf_frame: KlineFrame) -> str:
    state = program_htf_filter_state(htf_frame)
    lines = [
        f"## {state.timeframe} 上位过滤（程序预计算，无 LLM；禁止用本周期下单）",
        "",
        f"- 尖峰：{state.spike_direction} / {state.spike_grade}",
        f"- Always In 快照：{state.always_in}",
    ]
    if state.short_cap_reason:
        lines.append(f"- **挡 15m 做空侧**：{state.short_cap_reason}")
    else:
        lines.append("- 当前未触发做空侧上位盖帽")
    if state.long_cap_reason:
        lines.append(f"- **挡 15m 做多侧**：{state.long_cap_reason}")
    lines.append(
        "- 若与 15m 方案冲突，以盖帽为准 → `order_type=不下单`（程序也会强制）。"
    )
    return "\n".join(lines) + "\n"


def render_9_0p_short_cap_block(reason: str) -> str:
    return (
        "## §9.0P 逆势侧盖帽（本轮回生效）\n\n"
        f"- **禁止做空侧**计划型限价（含 AIS 反弹至阻力）：{reason}\n"
        "- 仅 wait 或顺尖峰方向；细则见「二元决策」§9.0P 逆势侧盖帽。\n"
    )


def apply_9_0p_cap_guard(
    stage2: dict[str, Any],
    *,
    stage1_json: dict[str, Any],
    kline_frame: KlineFrame,
    htf_frame: KlineFrame | None = None,
    market_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Force wait/no-order when §9.0P cap blocks the planned direction."""
    if not isinstance(stage2, dict) or not isinstance(stage1_json, dict):
        return stage2
    decision = stage2.get("decision")
    if not isinstance(decision, dict):
        return stage2
    reason = cap_violation_for_decision(
        decision,
        stage1_json,
        kline_frame,
        htf_frame,
        market_state=market_state,
    )
    if not reason:
        return stage2

    from pa_agent.ai.stage2_normalizer import DECISION_REASONING_MAX_LEN

    decision = dict(decision)
    decision["order_type"] = "不下单"
    for key in (
        "order_direction",
        "entry_price",
        "stop_loss_price",
        "take_profit_price",
        "take_profit_price_2",
        "entry_rule",
        "entry_basis_bar",
        "entry_basis_extreme",
        "estimated_win_rate",
    ):
        decision[key] = None

    prefix = f"【程序§9.0P盖帽】{reason}；改为不下单。 "
    existing = str(decision.get("reasoning") or "")
    budget = max(0, DECISION_REASONING_MAX_LEN - len(prefix))
    body = existing if len(existing) <= budget else existing[: max(0, budget - 1)] + "…"
    decision["reasoning"] = (prefix + body)[:DECISION_REASONING_MAX_LEN]

    terminal = dict(stage2.get("terminal") or {})
    terminal["outcome"] = "wait"
    terminal["node_id"] = "cap_9_0p"
    terminal["label"] = "§9.0P 逆势侧盖帽"

    out = dict(stage2)
    out["decision"] = decision
    out["terminal"] = terminal
    return out