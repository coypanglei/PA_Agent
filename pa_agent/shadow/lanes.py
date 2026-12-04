"""Extra Stage-2 runs under alternate MarketState (paper lanes)."""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from pa_agent.ai.json_validator import Ok, ValidationError, coalesce_model_json_text
from pa_agent.ai.market_state import ShadowScenarioId, compute_market_state_shadow
from pa_agent.data.base import KlineFrame
from pa_agent.records.schema import AnalysisRecord
from pa_agent.strict_entry import (
    STRICT_ENTRY_LANE_ID,
    STRICT_ENTRY_LANE_LABEL,
    apply_strict_entry_if_enabled,
    strict_entry_prompt_block,
    strict_entry_rules_apply,
    strict_entry_rules_mode,
    strict_entry_shadow_lane_id,
)

if TYPE_CHECKING:
    from pa_agent.orchestrator.two_stage import TwoStageOrchestrator

logger = logging.getLogger(__name__)

LANE_LABELS: dict[str, str] = {
    "no_htf": "不卡1h",
    "no_cap": "无盖帽",
    STRICT_ENTRY_LANE_ID: STRICT_ENTRY_LANE_LABEL,
}


def _state_key(state: dict[str, Any] | None) -> str:
    if not isinstance(state, dict):
        return ""
    slim = {
        "allowed_order_sides": state.get("allowed_order_sides"),
        "short_cap_reason": state.get("short_cap_reason"),
        "long_cap_reason": state.get("long_cap_reason"),
    }
    return json.dumps(slim, sort_keys=True, ensure_ascii=False)


_KNOWN_SHADOW_LANES = frozenset({"no_htf", "no_cap", STRICT_ENTRY_LANE_ID})


def _lane_ids(settings: Any) -> list[ShadowScenarioId]:
    general = getattr(settings, "general", None)
    raw = getattr(general, "shadow_scenario_lanes", None) or ["no_htf", "no_cap"]
    allowed = set(_KNOWN_SHADOW_LANES)
    paper = strict_entry_shadow_lane_id(settings)
    if paper:
        allowed.add(paper)
    # Do not run the paper lane when the feature is switched off (would be a
    # duplicate Stage2 of production and get skipped anyway).
    if strict_entry_rules_mode(settings) == "off":
        allowed.discard(paper)
        allowed.discard(STRICT_ENTRY_LANE_ID)
    out: list[ShadowScenarioId] = []
    for item in raw:
        sid = str(item).strip()
        if sid in allowed and sid not in out:
            out.append(sid)  # type: ignore[arg-type]
    return out[:3]


def run_shadow_scenarios(
    orch: TwoStageOrchestrator,
    *,
    frame: KlineFrame,
    htf_frame: KlineFrame | None,
    stage1_json: dict,
    messages_s1: list[dict],
    reply_s1: Any,
    strategy_files: list[str],
    experience_entries: list,
    record: AnalysisRecord,
    previous_record: AnalysisRecord | None,
    cancel_token: Any,
    production_market_state: dict | None,
    thinking: bool,
    reasoning_effort: str | None,
) -> list[dict[str, Any]]:
    settings = orch._settings
    if not getattr(settings.general, "shadow_scenarios_enabled", False):
        return []
    if cancel_token.is_set():
        return []

    prod_key = _state_key(production_market_state)
    lanes: list[dict[str, Any]] = []
    flip_cooldown = int(getattr(settings.general, "structure_flip_cooldown_bars", 3) or 3)
    provider = getattr(settings, "provider", None)

    for lane_id in _lane_ids(settings):
        try:
            shadow_state = compute_market_state_shadow(
                stage1_json,
                frame,
                htf_frame=htf_frame,
                scenario_id=lane_id,
            ).to_dict()
        except Exception as exc:  # noqa: BLE001
            logger.warning("shadow %s market_state failed: %s", lane_id, exc)
            continue
        # confirm_retest uses the same caps as production; the difference is
        # the strict-entry prompt + post-filter, so it must not be skipped.
        paper_lane = strict_entry_shadow_lane_id(settings)
        if (
            _state_key(shadow_state) == prod_key
            and lane_id not in (STRICT_ENTRY_LANE_ID, paper_lane)
        ):
            logger.info("shadow lane %s skipped (same caps as production)", lane_id)
            continue
        if lane_id in (STRICT_ENTRY_LANE_ID, paper_lane) and not strict_entry_rules_apply(
            settings, lane_id=lane_id
        ):
            logger.info("shadow lane %s skipped (strict entry rules not in force)", lane_id)
            continue

        htf_for_prompt = None if lane_id == "no_htf" else htf_frame

        try:
            messages_s2 = orch._assembler.build_stage2_continuation(
                frame=frame,
                stage1_messages=messages_s1,
                stage1_reply_content=reply_s1.content,
                stage1_json=stage1_json,
                strategy_files=strategy_files,
                experience_entries=experience_entries,
                decision_stance=record.meta.decision_stance,
                previous_record=previous_record,
                enable_next_bar_prediction=False,
                enable_next_cycle_prediction=False,
                provider_settings=provider,
                use_prefix_chain=False,
                structure_flip_cooldown_bars=flip_cooldown,
                mt5_execution_settings=getattr(settings, "mt5_execution", None),
                htf_frame=htf_for_prompt,
                program_market_state=shadow_state,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("shadow %s build messages failed: %s", lane_id, exc)
            lanes.append(
                {
                    "id": lane_id,
                    "label": LANE_LABELS.get(lane_id, lane_id),
                    "market_state": shadow_state,
                    "error": str(exc),
                }
            )
            continue

        note_prefix = (
            f"\n\n--- 影子策略「{LANE_LABELS.get(lane_id, lane_id)}」---\n"
            "本 lane 与「正式」分开：遵守下列 MarketStateV1，给出完整 stage2 JSON；"
            "若可下单将走独立 MT5 magic（与正式单分开记账）。\n"
        )
        if lane_id in (STRICT_ENTRY_LANE_ID, paper_lane):
            note_prefix += (
                "本车道为纸面观察，不写 MT5 实盘inbox。"
                + strict_entry_prompt_block()
            )
        if messages_s2 and messages_s2[-1].get("role") == "user":
            messages_s2 = list(messages_s2)
            messages_s2[-1] = {
                **messages_s2[-1],
                "content": (messages_s2[-1].get("content") or "") + note_prefix,
            }

        validate_kwargs = {
            "kline_frame": frame,
            "decision_stance": record.meta.decision_stance,
            "stage1_json": stage1_json,
            "skip_next_bar": True,
            "previous_record": previous_record,
            "structure_flip_cooldown_bars": flip_cooldown,
            "htf_frame": htf_for_prompt,
            "market_state": shadow_state,
        }

        def _validate(reply: Any) -> Any:
            content = coalesce_model_json_text(
                getattr(reply, "content", None) or "",
                getattr(reply, "reasoning_content", None) or "",
            )
            return orch._validator.validate(
                "stage2",
                content,
                relaxed=orch._on_fallback_provider,
                glm_flash_lite=orch._glm_flash_lite(),
                **validate_kwargs,
            )

        try:
            reply = orch._stream_chat_resilient(
                messages_s2,
                on_reasoning_token=None,
                on_content_token=None,
                cancel_token=cancel_token,
                thinking=thinking,
                reasoning_effort=reasoning_effort,
                stage_label=f"Stage 2 shadow/{lane_id}",
                frame=frame,
                free_lane=None,
                free_lane_state={"tried": True},
                on_progress=None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("shadow %s API failed: %s", lane_id, exc)
            lanes.append(
                {
                    "id": lane_id,
                    "label": LANE_LABELS.get(lane_id, lane_id),
                    "market_state": shadow_state,
                    "error": str(exc),
                }
            )
            continue

        if cancel_token.is_set():
            break

        result = _validate(reply)
        if isinstance(result, ValidationError):
            lanes.append(
                {
                    "id": lane_id,
                    "label": LANE_LABELS.get(lane_id, lane_id),
                    "market_state": shadow_state,
                    "error": result.message or result.category,
                }
            )
            continue

        stage2_json = result.obj
        if isinstance(stage2_json, dict):
            stage2_json = apply_strict_entry_if_enabled(
                stage2_json,
                stage1_json,
                settings=settings,
                lane_id=lane_id,
                kline_frame=frame,
            )
        inner = (stage2_json.get("decision") or {}) if isinstance(stage2_json, dict) else {}
        lanes.append(
            {
                "id": lane_id,
                "label": LANE_LABELS.get(lane_id, lane_id),
                "market_state": shadow_state,
                "stage2_decision": stage2_json,
                "order_type": inner.get("order_type"),
                "order_direction": inner.get("order_direction"),
                "entry_price": inner.get("entry_price"),
                "stop_loss_price": inner.get("stop_loss_price"),
                "take_profit_price": inner.get("take_profit_price"),
                "trade_confidence": inner.get("trade_confidence"),
            }
        )
        logger.info(
            "shadow %s -> %s %s entry=%s",
            lane_id,
            inner.get("order_type"),
            inner.get("order_direction"),
            inner.get("entry_price"),
        )

    return lanes