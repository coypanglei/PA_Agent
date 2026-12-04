"""Execution-time market state vector (A1): single program source for caps + Stage2 prompt."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from pa_agent.ai.cap_9_0p import (
    HtfFilterState,
    combined_long_cap_reason,
    combined_short_cap_reason,
    program_htf_filter_state,
)
from pa_agent.data.base import KlineFrame

ShadowScenarioId = Literal["no_htf", "no_cap", "confirm_retest"]

_ALLOWED_SIDES = frozenset({"long", "short", "wait"})


def _derive_allowed_order_sides(
    short_cap: str | None,
    long_cap: str | None,
) -> tuple[str, ...]:
    sides: list[str] = []
    if not short_cap:
        sides.append("short")
    if not long_cap:
        sides.append("long")
    if not sides:
        return ("wait",)
    sides.append("wait")
    return tuple(sides)


@dataclass(frozen=True)
class MarketStateV1:
    symbol: str
    execution_timeframe: str
    filter_timeframe: str | None
    short_cap_reason: str | None
    long_cap_reason: str | None
    allowed_order_sides: tuple[str, ...] = field(default_factory=lambda: ("wait",))
    program_cycle_hint: str | None = None
    program_spike_direction: str | None = None
    program_spike_grade: str | None = None
    stage1_cycle_position: str | None = None
    cycle_position_divergence: bool = False
    htf: HtfFilterState | None = None

    def to_dict(self) -> dict[str, Any]:
        htf = self.htf
        return {
            "schema": "MarketStateV1",
            "symbol": self.symbol,
            "execution_timeframe": self.execution_timeframe,
            "filter_timeframe": self.filter_timeframe,
            "short_cap_reason": self.short_cap_reason,
            "long_cap_reason": self.long_cap_reason,
            "allowed_order_sides": list(self.allowed_order_sides),
            "program_cycle_hint": self.program_cycle_hint,
            "program_spike_direction": self.program_spike_direction,
            "program_spike_grade": self.program_spike_grade,
            "stage1_cycle_position": self.stage1_cycle_position,
            "cycle_position_divergence": self.cycle_position_divergence,
            "htf": None
            if htf is None
            else {
                "timeframe": htf.timeframe,
                "spike_direction": htf.spike_direction,
                "spike_grade": htf.spike_grade,
                "always_in": htf.always_in,
                "short_cap_reason": htf.short_cap_reason,
                "long_cap_reason": htf.long_cap_reason,
            },
        }


@dataclass(frozen=True)
class MarketStateV1View:
    """Rehydrated view from ``to_dict()`` for guards without recomputing."""

    short_cap_reason: str | None
    long_cap_reason: str | None
    allowed_order_sides: tuple[str, ...]

    @classmethod
    def from_mapping(cls, data: dict[str, Any] | None) -> MarketStateV1View | None:
        if not isinstance(data, dict):
            return None
        sides_raw = data.get("allowed_order_sides") or ["wait"]
        sides = tuple(
            s for s in (str(x).strip().lower() for x in sides_raw) if s in _ALLOWED_SIDES
        )
        if not sides:
            sides = ("wait",)
        return cls(
            short_cap_reason=data.get("short_cap_reason"),
            long_cap_reason=data.get("long_cap_reason"),
            allowed_order_sides=sides,
        )


def compute_market_state_v1(
    stage1_json: dict,
    exec_frame: KlineFrame,
    *,
    htf_frame: KlineFrame | None = None,
) -> MarketStateV1:
    """Build program state for Stage2 guards and prompts (no LLM on filter TF)."""
    short_cap = combined_short_cap_reason(stage1_json, exec_frame, htf_frame)
    long_cap = combined_long_cap_reason(stage1_json, exec_frame, htf_frame)
    allowed = _derive_allowed_order_sides(short_cap, long_cap)

    program_cycle_hint: str | None = None
    spike_dir: str | None = None
    spike_grade: str | None = None
    try:
        from pa_agent.ai.pa_indicators import compute_pa_formula_snapshot

        program_cycle_hint = compute_pa_formula_snapshot(exec_frame).suggested_cycle
    except Exception:  # noqa: BLE001
        pass
    try:
        from pa_agent.ai.spike_detection import detect_spike

        det = detect_spike(exec_frame)
        if det.grade != "none":
            spike_dir = str(det.direction)
            spike_grade = str(det.grade)
            if det.grade in ("minimum", "standard", "strong"):
                program_cycle_hint = "spike"
    except Exception:  # noqa: BLE001
        pass

    s1_cycle = str(stage1_json.get("cycle_position") or "").strip().lower() or None
    divergence = False
    if program_cycle_hint and s1_cycle and program_cycle_hint != s1_cycle:
        divergence = True

    return MarketStateV1(
        symbol=str(getattr(exec_frame, "symbol", "") or ""),
        execution_timeframe=str(getattr(exec_frame, "timeframe", "") or ""),
        filter_timeframe=(
            str(getattr(htf_frame, "timeframe", "") or "") if htf_frame else None
        ),
        short_cap_reason=short_cap,
        long_cap_reason=long_cap,
        allowed_order_sides=allowed,
        program_cycle_hint=program_cycle_hint,
        program_spike_direction=spike_dir,
        program_spike_grade=spike_grade,
        stage1_cycle_position=s1_cycle,
        cycle_position_divergence=divergence,
        htf=program_htf_filter_state(htf_frame) if htf_frame is not None else None,
    )


def compute_market_state_shadow(
    stage1_json: dict,
    exec_frame: KlineFrame,
    *,
    htf_frame: KlineFrame | None,
    scenario_id: ShadowScenarioId,
) -> MarketStateV1:
    """Alternate caps for shadow / paper lanes (same snapshot, different rules)."""
    if scenario_id == "no_htf":
        return compute_market_state_v1(stage1_json, exec_frame, htf_frame=None)
    if scenario_id == "no_cap":
        base = compute_market_state_v1(stage1_json, exec_frame, htf_frame=htf_frame)
        return replace(
            base,
            short_cap_reason=None,
            long_cap_reason=None,
            allowed_order_sides=("long", "short", "wait"),
            htf=None,
        )
    if scenario_id == "confirm_retest":
        # Same caps as production; entry tightening is applied in the lane runner.
        return compute_market_state_v1(stage1_json, exec_frame, htf_frame=htf_frame)
    raise ValueError(f"unknown shadow scenario {scenario_id!r}")


def render_market_state_v1_prompt_block(
    state: MarketStateV1 | dict[str, Any],
    *,
    compact_json: bool = True,
) -> str:
    """Stage2 user prompt block — program state is authoritative for caps."""
    if isinstance(state, MarketStateV1):
        data = state.to_dict()
    else:
        data = dict(state)
    if compact_json:
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        sides = data.get("allowed_order_sides") or ["wait"]
        return (
            "## MarketStateV1（程序只读；`allowed_order_sides` 与 caps 优先于逆势三价）\n\n"
            f"允许: {','.join(sides)}。\n\n"
            f"```json\n{payload}\n```\n"
        )
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    sides = data.get("allowed_order_sides") or ["wait"]
    lines = [
        "## 程序 MarketStateV1（只读，策略与三价须遵守）",
        "",
        "以下 JSON 由程序在 Stage2 前计算，**不得**无视 `allowed_order_sides` 与 cap 字段逆势下单。",
        f"- **允许动作**：{', '.join(sides)}（`short`/`long` 指可评估该方向三价；`wait` 始终允许）",
    ]
    if data.get("short_cap_reason"):
        lines.append(f"- **做空盖帽**：{data['short_cap_reason']}")
    if data.get("long_cap_reason"):
        lines.append(f"- **做多盖帽**：{data['long_cap_reason']}")
    if data.get("cycle_position_divergence"):
        lines.append(
            "- **周期分歧**：程序 `program_cycle_hint` 与阶段一 `cycle_position` 不一致；"
            "以 caps 与 allowed 为准，勿强行逆势。"
        )
    lines.extend(["", "```json", payload, "```", ""])
    return "\n".join(lines)