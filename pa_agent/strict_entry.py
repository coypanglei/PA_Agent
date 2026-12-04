"""Shadow/dry-run-only entry tightening: climax wait + slightly higher stop floor.

These rules must never silently change the production (正式) live path.
They apply only when ``general.strict_entry_rules_mode`` says so:

* ``off`` — never apply
* ``dry_run_only`` — only when ``mt5_execution.dry_run`` is True
* ``nonlive_shadow_or_dry_run`` (default) — dry_run, or a shadow lane that is
  *not* listed in ``mt5_live_lanes`` (paper observation, no MT5)

The dedicated paper lane id is ``confirm_retest``. It is intentionally absent
from ``live_lanes._MT5_LANE_IDS`` and from magic-number offsets, so it cannot
place MT5 orders even if someone adds it to ``mt5_live_lanes``.
"""
from __future__ import annotations

import copy
import logging
from types import SimpleNamespace
from typing import Any, Literal, Mapping

logger = logging.getLogger(__name__)

STRICT_ENTRY_LANE_ID = "confirm_retest"
STRICT_ENTRY_LANE_LABEL = "确认回踩/严止损(纸面)"

StrictEntryMode = Literal["off", "dry_run_only", "nonlive_shadow_or_dry_run"]

_CLIMAX_HOT = frozenset({"warning", "triggered"})
_CONFIRMED_RETEST_PATTERNS = frozenset({"breakout_pullback"})
_MISSING_SIGNAL = frozenset({"", "none", "null", "invalid", "n/a", "na"})

DEFAULT_STRICT_MIN_STOP_ATR = 0.50
DEFAULT_STRICT_MIN_STOP_MEDIAN = 0.70


def _general(settings: Any) -> Any:
    return getattr(settings, "general", None) if settings is not None else None


def _mt5(settings: Any) -> Any:
    return getattr(settings, "mt5_execution", None) if settings is not None else None


def _risk(settings: Any) -> Any:
    return getattr(settings, "risk", None) if settings is not None else None


def strict_entry_rules_mode(settings: Any) -> str:
    raw = str(getattr(_general(settings), "strict_entry_rules_mode", "") or "").strip()
    if raw in ("off", "dry_run_only", "nonlive_shadow_or_dry_run"):
        return raw
    return "nonlive_shadow_or_dry_run"


def strict_entry_shadow_lane_id(settings: Any) -> str:
    raw = str(getattr(_general(settings), "strict_entry_shadow_lane", "") or "").strip()
    return raw or STRICT_ENTRY_LANE_ID


def is_strict_entry_lane(lane_id: str | None, settings: Any = None) -> bool:
    lid = str(lane_id or "").strip()
    return bool(lid) and lid == strict_entry_shadow_lane_id(settings)


def _is_dry_run(settings: Any) -> bool:
    return bool(getattr(_mt5(settings), "dry_run", False))


def _lane_is_live_mt5(settings: Any, lane_id: str | None) -> bool:
    lid = str(lane_id or "").strip() or "production"
    # The paper lane is hard-excluded from MT5 even if misconfigured.
    if is_strict_entry_lane(lid, settings):
        return False
    try:
        from pa_agent.mt5_bridge.live_lanes import resolve_mt5_live_lanes

        return lid in resolve_mt5_live_lanes(settings)
    except Exception:  # noqa: BLE001
        return lid == "production"


def strict_entry_rules_apply(
    settings: Any,
    *,
    lane_id: str | None = None,
) -> bool:
    """Return True when climax-wait + raised stop floor should run."""
    mode = strict_entry_rules_mode(settings)
    if mode == "off":
        return False
    dry = _is_dry_run(settings)
    if mode == "dry_run_only":
        return dry
    # nonlive_shadow_or_dry_run
    if dry:
        return True
    lid = str(lane_id or "").strip()
    if is_strict_entry_lane(lid, settings):
        return not _lane_is_live_mt5(settings, lid)
    # Other shadow lanes (no_htf / no_cap) currently may be live MT5 — do not apply.
    return False


def strict_stop_floor_params(settings: Any) -> tuple[float, float]:
    risk = _risk(settings)
    atr = DEFAULT_STRICT_MIN_STOP_ATR
    med = DEFAULT_STRICT_MIN_STOP_MEDIAN
    if risk is not None:
        atr = float(getattr(risk, "strict_min_stop_risk_atr", atr) or atr)
        med = float(getattr(risk, "strict_min_stop_median_range_ratio", med) or med)
    return max(0.0, atr), max(0.0, med)


def risk_settings_with_strict_stop_floor(risk_settings: Any, settings: Any) -> Any:
    """Copy of *risk_settings* with min-stop fields replaced by the strict floor."""
    atr, med = strict_stop_floor_params(settings)
    if risk_settings is None:
        return SimpleNamespace(min_stop_risk_atr=atr, min_stop_median_range_ratio=med)
    return SimpleNamespace(
        **{
            **(
                vars(risk_settings)
                if hasattr(risk_settings, "__dict__")
                else {}
            ),
            "min_stop_risk_atr": atr,
            "min_stop_median_range_ratio": med,
            "min_rr": getattr(risk_settings, "min_rr", 1.2),
            "max_tp1_rr": getattr(risk_settings, "max_tp1_rr", None),
            "effective_max_tp1_rr": getattr(
                risk_settings, "effective_max_tp1_rr", getattr(risk_settings, "min_rr", 1.2)
            ),
        }
    )


def _as_mapping(obj: Any) -> dict[str, Any]:
    return dict(obj) if isinstance(obj, Mapping) else {}


def _stage1_from_bundle(stage1_json: Any, stage2_json: Any) -> dict[str, Any]:
    s1 = _as_mapping(stage1_json)
    if s1:
        return s1
    s2 = _as_mapping(stage2_json)
    diag = s2.get("diagnosis_summary")
    return _as_mapping(diag)


def climax_or_transitioning(stage1_json: Any) -> bool:
    s1 = _as_mapping(stage1_json)
    climax = str(s1.get("climax_risk") or "").strip().lower()
    phase = str(s1.get("market_phase") or "").strip().lower()
    return climax in _CLIMAX_HOT or phase == "transitioning"


def _pattern_list(stage1_json: Any) -> list[str]:
    s1 = _as_mapping(stage1_json)
    raw = s1.get("detected_patterns") or []
    if not isinstance(raw, list):
        return []
    return [str(x).strip().lower() for x in raw if x is not None]


def _signal_bar(stage1_json: Any, stage2_json: Any) -> dict[str, Any]:
    s2 = _as_mapping(stage2_json)
    s1 = _as_mapping(stage1_json)
    for blob in (s2, s1):
        ba = blob.get("bar_analysis")
        if isinstance(ba, Mapping):
            sb = ba.get("signal_bar")
            if isinstance(sb, Mapping):
                return dict(sb)
    return {}


def is_confirmed_retest(stage1_json: Any, stage2_json: Any = None) -> bool:
    """True when contemporaneous fields show a breakout-retest (do not block)."""
    s1 = _as_mapping(stage1_json)
    pats = set(_pattern_list(s1))
    if pats & _CONFIRMED_RETEST_PATTERNS:
        return True
    sb = _signal_bar(s1, stage2_json)
    pat = str(sb.get("pattern") or "").strip().lower()
    if pat in _CONFIRMED_RETEST_PATTERNS:
        return True
    # Explicit entry_setup_type used by some stage2 bar_analysis blobs
    s2 = _as_mapping(stage2_json)
    ba = s2.get("bar_analysis") if isinstance(s2.get("bar_analysis"), Mapping) else {}
    setup = str((ba or {}).get("entry_setup_type") or s1.get("entry_setup_type") or "").lower()
    if "breakout_pullback" in setup or setup in {"breakout_retest", "retest"}:
        return True
    return False


def has_qualified_signal_bar(stage1_json: Any, stage2_json: Any = None) -> bool:
    sb = _signal_bar(stage1_json, stage2_json)
    if not sb:
        return False
    bar = sb.get("bar")
    pat = str(sb.get("pattern") or "").strip().lower()
    quality = str(sb.get("quality") or "").strip().lower()
    if bar in (None, "", "null"):
        return False
    if pat in _MISSING_SIGNAL:
        return False
    if quality in _MISSING_SIGNAL:
        return False
    return True


def is_planned_limit(stage2_json: Any) -> bool:
    s2 = _as_mapping(stage2_json)
    dec = s2.get("decision") if isinstance(s2.get("decision"), Mapping) else s2
    return str((dec or {}).get("order_type") or "").strip() == "限价单"


def should_block_planned_limit_in_climax(
    stage1_json: Any,
    stage2_json: Any,
    settings: Any = None,
) -> bool:
    if settings is not None and not bool(
        getattr(_general(settings), "strict_block_planned_limit_in_climax", True)
    ):
        return False
    if not is_planned_limit(stage2_json):
        return False
    if not climax_or_transitioning(stage1_json):
        return False
    if is_confirmed_retest(stage1_json, stage2_json):
        return False
    # Qualified independent signal bar (e.g. SPS with a real bar) is a confirmation.
    if has_qualified_signal_bar(stage1_json, stage2_json):
        return False
    return True


def planned_limit_block_reason(stage1_json: Any) -> str:
    s1 = _as_mapping(stage1_json)
    climax = s1.get("climax_risk") or "none"
    phase = s1.get("market_phase") or "n/a"
    return (
        "strict_entry: climax/transition planned limit blocked "
        f"(climax_risk={climax}, market_phase={phase}); "
        "wait for pullback/breakout-retest confirmation"
    )


def stamp_strict_stop_floor(decision: dict[str, Any], settings: Any) -> dict[str, Any]:
    atr, med = strict_stop_floor_params(settings)
    decision["_strict_stop_floor"] = {"atr_mult": atr, "med_ratio": med}
    return decision


def _maybe_block_tight_stop(
    dec: dict[str, Any],
    meta: dict[str, Any],
    *,
    settings: Any,
    kline_frame: Any = None,
    atr: float | None = None,
    median_range: float | None = None,
    lane_id: str | None = None,
) -> None:
    """If a remaining order is tighter than the strict floor, convert to 不下单."""
    if str(dec.get("order_type") or "").strip() not in {"限价单", "突破单", "市价单"}:
        return
    try:
        entry = float(dec.get("entry_price"))
        sl = float(dec.get("stop_loss_price"))
    except (TypeError, ValueError):
        return
    risk = abs(entry - sl)
    from pa_agent.util.trade_metrics import min_stop_risk_required, stop_risk_too_tight_message

    atr_mult, med_ratio = strict_stop_floor_params(settings)
    risk_ns = SimpleNamespace(min_stop_risk_atr=atr_mult, min_stop_median_range_ratio=med_ratio)
    min_req = min_stop_risk_required(
        risk_settings=risk_ns,
        kline_frame=kline_frame,
        atr=atr,
        median_range=median_range,
    )
    if min_req <= 0:
        return
    msg = stop_risk_too_tight_message(risk, min_req, atr=atr, median_range=median_range)
    if not msg:
        return
    prev_type = dec.get("order_type")
    dec["order_type"] = "不下单"
    dec["order_direction"] = None
    prev = str(dec.get("reasoning") or "").strip()
    prefix = "【严入口纸面规则】止损低于本车道抬高后的下限。"
    dec["reasoning"] = f"{prefix} {msg}" + (f" 原推理：{prev}" if prev else "")
    meta["blocked_tight_stop"] = True
    meta["previous_order_type"] = prev_type
    meta["reason"] = msg
    logger.info("strict entry blocked tight stop lane=%s: %s", lane_id, msg)


def apply_strict_entry_to_stage2(
    stage2_json: Any,
    stage1_json: Any,
    *,
    settings: Any,
    lane_id: str | None = None,
    kline_frame: Any = None,
    atr: float | None = None,
    median_range: float | None = None,
) -> Any:
    """Coerce a Stage2 bundle when the isolation mode applies. No-op otherwise."""
    if not isinstance(stage2_json, dict):
        return stage2_json
    if not strict_entry_rules_apply(settings, lane_id=lane_id):
        return stage2_json
    out = copy.deepcopy(stage2_json)
    dec = out.get("decision")
    if not isinstance(dec, dict):
        dec = {}
        out["decision"] = dec
    meta = {
        "applied": True,
        "lane_id": lane_id,
        "mode": strict_entry_rules_mode(settings),
        "blocked_planned_limit": False,
        "blocked_tight_stop": False,
        "confirmed_retest": is_confirmed_retest(stage1_json, out),
        "climax_or_transition": climax_or_transitioning(stage1_json),
    }
    if should_block_planned_limit_in_climax(stage1_json, out, settings):
        reason = planned_limit_block_reason(stage1_json)
        prev_type = dec.get("order_type")
        dec["order_type"] = "不下单"
        dec["order_direction"] = None
        # Keep prices for audit, but mark why this was withheld.
        prev = str(dec.get("reasoning") or "").strip()
        prefix = "【严入口纸面规则】转换期/高潮下不挂无确认的计划型限价，改为等待回踩或突破回踩确认。"
        dec["reasoning"] = f"{prefix} {reason}" + (f" 原推理：{prev}" if prev else "")
        meta["blocked_planned_limit"] = True
        meta["previous_order_type"] = prev_type
        meta["reason"] = reason
        logger.info("strict entry blocked planned limit lane=%s: %s", lane_id, reason)
    if str(dec.get("order_type") or "").strip() in {"限价单", "突破单", "市价单"}:
        stamp_strict_stop_floor(dec, settings)
        _maybe_block_tight_stop(
            dec,
            meta,
            settings=settings,
            kline_frame=kline_frame,
            atr=atr,
            median_range=median_range,
            lane_id=lane_id,
        )
    dec["_strict_entry"] = meta
    out["decision"] = dec
    return out


def apply_strict_entry_if_enabled(
    stage2_json: Any,
    stage1_json: Any,
    *,
    settings: Any,
    lane_id: str | None = None,
    kline_frame: Any = None,
    atr: float | None = None,
    median_range: float | None = None,
) -> Any:
    try:
        return apply_strict_entry_to_stage2(
            stage2_json,
            stage1_json,
            settings=settings,
            lane_id=lane_id,
            kline_frame=kline_frame,
            atr=atr,
            median_range=median_range,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("strict entry hook failed (left decision unchanged): %s", exc)
        return stage2_json


def strict_entry_prompt_block() -> str:
    return (
        "\n\n## 严入口规则（仅本纸面/dry_run 车道，不影响正式实盘提示词）\n"
        "当 `climax_risk` 为 warning 或 triggered，或 `market_phase=transitioning` 时：\n"
        "- **禁止**再按 §9.0P 在近处支撑/阻力挂没有确认信号的计划型限价（尤其是浅止损）。\n"
        "- 改为 **wait**，或仅在已确认的回踩/突破回踩后给出方案"
        "（`detected_patterns` 或 `signal_bar.pattern` 含 `breakout_pullback`，"
        "或存在质量合格的独立信号棒）。\n"
        "- 不要改成市价追突破或 SCS。\n"
        "- 止损须满足更严的下限（程序会按本车道的 ATR/中位波幅门槛校验）。\n"
    )
