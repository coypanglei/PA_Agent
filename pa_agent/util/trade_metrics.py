"""Risk/reward and estimated win-rate helpers for trading decisions."""
from __future__ import annotations

import math
from typing import Any


def is_live_limit_entry_crossed(
    *,
    entry: float,
    direction: object,
    bid: float,
    ask: float,
    tick: float,
) -> bool:
    """True when bid/ask has traded through a limit entry (execution-time cross)."""
    long = is_long_direction(direction)
    t = tick if tick > 0 else 0.0
    if long is True:
        return ask <= entry + t
    if long is False:
        return bid >= entry - t
    return False


def is_long_direction(direction: object) -> bool | None:
    """Return True for long, False for short, None if unknown."""
    text = str(direction or "").strip().lower()
    if not text:
        return None
    if "多" in text or text in ("long", "buy", "bull"):
        return True
    if "空" in text or text in ("short", "sell", "bear"):
        return False
    return None


def _finite_positive(value: object) -> bool:
    """True when *value* is a real, finite, positive number (bool excluded)."""
    if isinstance(value, bool):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number > 0


def compute_risk_reward(
    entry: object,
    take_profit: object,
    stop_loss: object,
    direction: object,
) -> dict[str, float | str] | None:
    """Compute risk/reward distances and reward:risk ratio (盈亏比).

    Returns None when prices are invalid or risk is zero.
    """
    try:
        e = float(entry)
        tp = float(take_profit)
        sl = float(stop_loss)
    except (TypeError, ValueError):
        return None

    long = is_long_direction(direction)
    if long is True:
        risk = e - sl
        reward = tp - e
    elif long is False:
        risk = sl - e
        reward = e - tp
    else:
        if tp > e and sl < e:
            risk = e - sl
            reward = tp - e
        elif tp < e and sl > e:
            risk = sl - e
            reward = e - tp
        else:
            return None

    if risk <= 0 or reward <= 0:
        return None

    ratio = reward / risk
    return {
        "risk": risk,
        "reward": reward,
        "ratio": ratio,
        "ratio_text": f"{ratio:.2f} : 1",
    }


def format_estimated_win_rate(decision: dict[str, Any]) -> str | None:
    """Format model-provided estimated_win_rate (0–100) for display."""
    value = decision.get("estimated_win_rate")
    if value is None or value == "":
        return None
    try:
        pct = max(0, min(100, int(float(str(value).strip()))))
    except (ValueError, TypeError):
        return None
    return f"{pct}%"


def format_estimated_win_rate_reasoning(decision: dict[str, Any]) -> str:
    return str(decision.get("estimated_win_rate_reasoning", "") or "").strip()


# Lower/upper fallback when RiskSettings is not passed.
# 可配置入口见 pa_agent.config.settings.RiskSettings（min_rr / max_tp1_rr），
# GUI：「设置 → 其他通用设置 → 盈亏比下限/上限」。
MIN_RISK_REWARD_RATIO = 1.2
# Upper cap on TP1 reward:risk — enforced by widening stop, not by shrinking TP1.
MAX_TP1_RISK_REWARD_RATIO = 1.2


def _rr_bounds(risk_settings: Any = None) -> tuple[float, float]:
    """Resolve (min_rr, max_tp1_rr) from config, falling back to module constants.

    单一来源：配置与提示词共用同一组数值，避免「模型看到的下限」与
    「程序校验的下限」脱节。
    """
    if risk_settings is None:
        return MIN_RISK_REWARD_RATIO, MAX_TP1_RISK_REWARD_RATIO
    lo = float(getattr(risk_settings, "min_rr", MIN_RISK_REWARD_RATIO))
    # 优先用 effective_max_tp1_rr（上限未显式设置时跟随下限）
    eff = getattr(risk_settings, "effective_max_tp1_rr", None)
    if eff is not None:
        return lo, float(eff)
    raw = getattr(risk_settings, "max_tp1_rr", None)
    hi = float(raw) if raw is not None else lo
    return lo, hi


def min_risk_reward_ratio(
    decision_stance: str | None = None,
    *,
    risk_settings: Any = None,
) -> float:
    """Minimum reward:risk ratio required to place an order.

    ``decision_stance`` 保留仅为兼容既有调用点（四档目前共用同一数值）。
    实际数值优先取 ``risk_settings.min_rr``，缺省回退模块常量。
    """
    _ = decision_stance  # kept for call-site compatibility
    return _rr_bounds(risk_settings)[0]


def _stop_risk_floor_params(risk_settings: Any = None) -> tuple[float, float]:
    atr_mult = 0.35
    med_ratio = 0.6
    if risk_settings is not None:
        atr_mult = float(getattr(risk_settings, "min_stop_risk_atr", atr_mult) or 0.0)
        med_ratio = float(getattr(risk_settings, "min_stop_median_range_ratio", med_ratio) or 0.0)
    return max(0.0, atr_mult), max(0.0, med_ratio)


def median_bar_range(bars_asc: list[Any], idx: int, *, lookback: int = 14) -> float:
    """Median high-low of recent closed bars (same rule as backtest desk `tight`)."""
    start = max(0, idx - lookback + 1)
    ranges = [float(b.high) - float(b.low) for b in bars_asc[start : idx + 1]]
    ranges = [r for r in ranges if r > 0]
    if not ranges:
        return 0.0
    ranges.sort()
    return ranges[len(ranges) // 2]


def atr14_at_index(bars_asc: list[Any], idx: int, period: int = 14) -> float | None:
    if idx < period or len(bars_asc) <= idx:
        return None
    trs: list[float] = []
    for i in range(idx - period + 1, idx + 1):
        h = float(bars_asc[i].high)
        l = float(bars_asc[i].low)
        prev_c = float(bars_asc[i - 1].close) if i > 0 else float(bars_asc[i].open)
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    if len(trs) < period:
        return None
    return sum(trs[-period:]) / period


def min_stop_risk_required(
    *,
    risk_settings: Any = None,
    bars_asc: list[Any] | None = None,
    bar_index: int | None = None,
    kline_frame: Any = None,
    atr: float | None = None,
    median_range: float | None = None,
) -> float:
    """Minimum |entry-stop| distance from ATR and/or recent median range."""
    if bars_asc is None and kline_frame is not None:
        bars_nf = list(getattr(kline_frame, "bars", None) or [])
        if bars_nf:
            bars_asc = list(reversed(bars_nf))
            bar_index = len(bars_asc) - 1
    atr_mult, med_ratio = _stop_risk_floor_params(risk_settings)
    parts: list[float] = []
    if atr_mult > 0:
        atr_val = atr
        if atr_val is None and kline_frame is not None:
            ind = getattr(kline_frame, "indicators", None)
            series = getattr(ind, "atr14", ()) if ind is not None else ()
            if series:
                v = float(series[0])
                if math.isfinite(v) and v > 0:
                    atr_val = v
        if atr_val is None and bars_asc is not None and bar_index is not None:
            atr_val = atr14_at_index(bars_asc, bar_index)
        if atr_val is not None and atr_val > 0:
            parts.append(atr_mult * atr_val)
    med = median_range
    if med is None and med_ratio > 0 and bars_asc is not None and bar_index is not None:
        med = median_bar_range(bars_asc, bar_index)
    if med_ratio > 0 and med is not None and med > 0:
        parts.append(med_ratio * med)
    return max(parts) if parts else 0.0


def stop_risk_too_tight_message(
    risk: float,
    min_required: float,
    *,
    atr: float | None = None,
    median_range: float | None = None,
) -> str | None:
    if min_required <= 0 or risk >= min_required - 1e-9:
        return None
    extra = ""
    if atr is not None and atr > 0:
        extra = f", ATR14≈{atr:.4g}"
    if median_range is not None and median_range > 0:
        extra += f", 中位振幅≈{median_range:.4g}"
    return (
        f"decision prices: stop risk {risk:.4g} below minimum {min_required:.4g} "
        f"(噪音止损{extra})；放宽结构止损或 order_type=不下单"
    )


def max_risk_reward_ratio(risk_settings: Any = None) -> float | None:
    """Maximum TP1 reward:risk after program stop adjustment."""
    return _rr_bounds(risk_settings)[1]


def widen_stop_for_min_risk(
    entry: float,
    stop_loss: float,
    direction: object,
    min_risk: float,
    *,
    tick: float | None = None,
) -> float | None:
    """Move stop outward so |entry-stop| >= *min_risk* (same rule as the MT5 gate)."""
    if min_risk <= 0:
        return None
    long = is_long_direction(direction)
    t = tick if tick and tick > 0 else 0.0
    if long is True:
        risk = entry - stop_loss
        if risk >= min_risk - 1e-9:
            return None
        ideal = entry - min_risk
        candidates: list[float] = [ideal]
        if t:
            for round_down in (True, False):
                scaled = ideal / t
                aligned = (
                    math.floor(scaled + 1e-12) * t
                    if round_down
                    else math.ceil(scaled - 1e-12) * t
                )
                if aligned < entry:
                    candidates.append(aligned)
        best: float | None = None
        for c in candidates:
            if c >= entry or entry - c + 1e-9 < min_risk:
                continue
            if c >= stop_loss:
                continue
            if best is None or c > best:
                best = c
        return best
    if long is False:
        risk = stop_loss - entry
        if risk >= min_risk - 1e-9:
            return None
        ideal = entry + min_risk
        candidates = [ideal]
        if t:
            for round_down in (False, True):
                scaled = ideal / t
                aligned = (
                    math.floor(scaled + 1e-12) * t
                    if round_down
                    else math.ceil(scaled - 1e-12) * t
                )
                if aligned > entry:
                    candidates.append(aligned)
        best = None
        for c in candidates:
            if c <= entry or c - entry + 1e-9 < min_risk:
                continue
            if c <= stop_loss:
                continue
            if best is None or c < best:
                best = c
        return best
    return None


def adjust_decision_stop_for_min_risk(
    decision: dict[str, Any],
    *,
    kline_frame: Any = None,
    tick: float | None = None,
    risk_settings: Any = None,
) -> bool:
    """Widen stop_loss_price in-place to satisfy gate min stop risk (ATR / median range)."""
    if decision.get("order_type") not in ("限价单", "突破单", "市价单"):
        return False
    try:
        entry = float(decision["entry_price"])
        sl = float(decision["stop_loss_price"])
    except (TypeError, ValueError, KeyError):
        return False
    min_risk = min_stop_risk_required(risk_settings=risk_settings, kline_frame=kline_frame)
    if min_risk <= 0:
        return False
    if tick is None and kline_frame is not None:
        from pa_agent.util.price_tick import infer_price_tick_from_frame

        tick = infer_price_tick_from_frame(kline_frame)
    new_sl = widen_stop_for_min_risk(
        entry,
        sl,
        decision.get("order_direction"),
        min_risk,
        tick=tick,
    )
    if new_sl is None or abs(new_sl - sl) < 1e-12:
        return False
    decision["stop_loss_price"] = new_sl
    return True


def _structure_resistance_caps(
    entry: float,
    stage1_json: dict[str, Any] | None,
) -> list[float]:
    """Resistance zone highs above *entry*, near→far (stage1 contract)."""
    if not isinstance(stage1_json, dict):
        return []
    try:
        from pa_agent.gui.support_resistance import levels_from_stage1_diagnosis

        levels = levels_from_stage1_diagnosis(stage1_json)
    except Exception:
        return []
    caps = [
        float(lv.high)
        for lv in levels
        if getattr(lv, "kind", "") == "resistance" and float(lv.high) > entry + 1e-9
    ]
    return sorted(set(caps))


def _structure_support_floors(
    entry: float,
    stage1_json: dict[str, Any] | None,
) -> list[float]:
    """Support zone lows below *entry*, near→far."""
    if not isinstance(stage1_json, dict):
        return []
    try:
        from pa_agent.gui.support_resistance import levels_from_stage1_diagnosis

        levels = levels_from_stage1_diagnosis(stage1_json)
    except Exception:
        return []
    floors = [
        float(lv.low)
        for lv in levels
        if getattr(lv, "kind", "") == "support" and float(lv.low) < entry - 1e-9
    ]
    return sorted(set(floors), reverse=True)


def _recent_swing_extreme_cap(
    kline_frame: Any,
    *,
    long: bool,
    lookback: int = 8,
) -> float | None:
    bars = list(getattr(kline_frame, "bars", None) or [])
    if not bars:
        return None
    sample = bars[:lookback]
    try:
        if long:
            return max(float(getattr(b, "high")) for b in sample)
        return min(float(getattr(b, "low")) for b in sample)
    except (TypeError, ValueError):
        return None


def adjust_decision_tp1_for_min_rr(
    decision: dict[str, Any],
    *,
    kline_frame: Any = None,
    stage1_json: dict[str, Any] | None = None,
    tick: float | None = None,
    risk_settings: Any = None,
    decision_stance: str | None = None,
) -> bool:
    """Raise (long) or lower (short) TP1 to meet min_rr after stop was widened.

    TP1 is capped by stage1 resistance/support (near levels first).
    """
    if decision.get("order_type") not in ("限价单", "突破单", "市价单"):
        return False
    try:
        entry = float(decision["entry_price"])
        tp = float(decision["take_profit_price"])
        sl = float(decision["stop_loss_price"])
    except (TypeError, ValueError, KeyError):
        return False
    direction = decision.get("order_direction")
    rr = compute_risk_reward(entry, tp, sl, direction)
    if rr is None:
        return False
    min_rr = min_risk_reward_ratio(decision_stance, risk_settings=risk_settings)
    if float(rr["ratio"]) >= min_rr - 1e-9:
        return False

    if tick is None and kline_frame is not None:
        from pa_agent.util.price_tick import infer_price_tick_from_frame

        tick = infer_price_tick_from_frame(kline_frame)
    t = tick if tick and tick > 0 else 0.0
    risk = float(rr["risk"])
    required_reward = min_rr * risk
    long = is_long_direction(direction)
    old_tp = tp
    new_tp: float

    if long is True:
        min_tp = entry + required_reward
        caps = _structure_resistance_caps(entry, stage1_json)
        if not caps:
            swing = _recent_swing_extreme_cap(kline_frame, long=True)
            if swing is not None and swing > entry:
                caps = [swing]
        if caps:
            placed = False
            for cap in caps:
                if min_tp > cap + 1e-9:
                    continue
                candidate = min(max(tp, min_tp), cap)
                if t:
                    candidate = min(math.ceil(candidate / t - 1e-12) * t, cap)
                probe = compute_risk_reward(entry, candidate, sl, direction)
                if probe is not None and float(probe["ratio"]) >= min_rr - 1e-9:
                    new_tp = candidate
                    placed = True
                    break
            if not placed:
                return False
        else:
            new_tp = min_tp
            if t:
                new_tp = math.ceil(new_tp / t - 1e-12) * t
    elif long is False:
        min_tp = entry - required_reward
        floors = _structure_support_floors(entry, stage1_json)
        if not floors:
            swing = _recent_swing_extreme_cap(kline_frame, long=False)
            if swing is not None and swing < entry:
                floors = [swing]
        if floors:
            placed = False
            for floor in floors:
                if min_tp < floor - 1e-9:
                    continue
                candidate = max(min(tp, min_tp), floor)
                if t:
                    candidate = max(math.floor(candidate / t + 1e-12) * t, floor)
                probe = compute_risk_reward(entry, candidate, sl, direction)
                if probe is not None and float(probe["ratio"]) >= min_rr - 1e-9:
                    new_tp = candidate
                    placed = True
                    break
            if not placed:
                return False
        else:
            new_tp = min_tp
            if t:
                new_tp = math.floor(new_tp / t + 1e-12) * t
    else:
        return False

    rr_probe = compute_risk_reward(entry, new_tp, sl, direction)
    if rr_probe is None or float(rr_probe["ratio"]) < min_rr - 1e-9:
        return False
    if abs(new_tp - old_tp) < 1e-12:
        return False

    decision["take_profit_price"] = new_tp
    try:
        tp2 = decision.get("take_profit_price_2")
        if tp2 is not None:
            tp2_f = float(tp2)
            if long is True and tp2_f <= new_tp + (t or 0):
                spread = max(tp2_f - old_tp, t or 0.01)
                decision["take_profit_price_2"] = new_tp + spread
            elif long is False and tp2_f >= new_tp - (t or 0):
                spread = max(old_tp - tp2_f, t or 0.01)
                decision["take_profit_price_2"] = new_tp - spread
    except (TypeError, ValueError):
        pass
    return True


def widen_stop_for_tp1_rr_cap(
    entry: float,
    take_profit: float,
    stop_loss: float,
    direction: object,
    *,
    tick: float | None = None,
    risk_settings: Any = None,
) -> float | None:
    """Move stop outward so TP1 RR <= configured cap (entry/TP unchanged).

    Long: lower stop; short: raise stop. Returns None if geometry cannot be fixed.

    ``risk_settings`` 决定上限（兼修正目标）；缺省时用模块常量（1.0），
    与改造前行为一致。
    """
    import math

    _min_rr, _max_rr = _rr_bounds(risk_settings)
    rr = compute_risk_reward(entry, take_profit, stop_loss, direction)
    if rr is None:
        return None
    ratio = float(rr["ratio"])
    if ratio <= _max_rr + 1e-9:
        return stop_loss

    reward = float(rr["reward"])
    min_risk = reward / _max_rr
    long = is_long_direction(direction)
    t = tick if tick and tick > 0 else 0.0
    min_rr = _min_rr

    def _ratio_for_stop(candidate: float) -> float | None:
        probe = compute_risk_reward(entry, take_profit, candidate, direction)
        if probe is None:
            return None
        return float(probe["ratio"])

    def _pick_tick_aligned_stop(ideal_stop: float, *, round_down: bool) -> float | None:
        if not t:
            return ideal_stop
        scaled = ideal_stop / t
        aligned = math.floor(scaled + 1e-12) * t if round_down else math.ceil(scaled - 1e-12) * t
        return aligned

    if long is True:
        ideal_stop = entry - min_risk
        if ideal_stop >= entry:
            return None
        candidates: list[float] = [ideal_stop]
        if t:
            candidates.extend(
                s
                for s in (
                    _pick_tick_aligned_stop(ideal_stop, round_down=True),
                    _pick_tick_aligned_stop(ideal_stop, round_down=False),
                )
                if s is not None
            )
        best: float | None = None
        best_ratio: float | None = None
        for candidate in candidates:
            if candidate >= entry:
                continue
            cand_ratio = _ratio_for_stop(candidate)
            if cand_ratio is None:
                continue
            if cand_ratio < min_rr - 1e-9 or cand_ratio > _max_rr + 1e-9:
                continue
            if best_ratio is None or cand_ratio > best_ratio:
                best = candidate
                best_ratio = cand_ratio
        return best
    if long is False:
        ideal_stop = entry + min_risk
        if ideal_stop <= entry:
            return None
        candidates = [ideal_stop]
        if t:
            candidates.extend(
                s
                for s in (
                    _pick_tick_aligned_stop(ideal_stop, round_down=False),
                    _pick_tick_aligned_stop(ideal_stop, round_down=True),
                )
                if s is not None
            )
        best = None
        best_ratio = None
        for candidate in candidates:
            if candidate <= entry:
                continue
            cand_ratio = _ratio_for_stop(candidate)
            if cand_ratio is None:
                continue
            if cand_ratio < min_rr - 1e-9 or cand_ratio > _max_rr + 1e-9:
                continue
            if best_ratio is None or cand_ratio > best_ratio:
                best = candidate
                best_ratio = cand_ratio
        return best
    return None


def adjust_decision_stop_for_tp1_rr_cap(
    decision: dict[str, Any],
    *,
    kline_frame: Any = None,
    tick: float | None = None,
    risk_settings: Any = None,
) -> bool:
    """Widen stop_loss_price in-place when TP1 RR exceeds the configured cap."""
    if decision.get("order_type") not in ("限价单", "突破单", "市价单"):
        return False
    try:
        entry = float(decision["entry_price"])
        tp = float(decision["take_profit_price"])
        sl = float(decision["stop_loss_price"])
    except (TypeError, ValueError, KeyError):
        return False

    if tick is None and kline_frame is not None:
        from pa_agent.util.price_tick import infer_price_tick_from_frame

        tick = infer_price_tick_from_frame(kline_frame)

    new_sl = widen_stop_for_tp1_rr_cap(
        entry, tp, sl, decision.get("order_direction"), tick=tick,
        risk_settings=risk_settings,
    )
    if new_sl is None or abs(new_sl - sl) < 1e-12:
        return False
    decision["stop_loss_price"] = new_sl
    return True


def passes_trader_equation(
    win_rate_pct: float,
    risk: float,
    reward: float,
) -> bool:
    """Brooks equation: win_rate × reward > (1 - win_rate) × risk."""
    if risk <= 0 or reward <= 0:
        return False
    p = max(0.0, min(100.0, float(win_rate_pct))) / 100.0
    return p * reward > (1.0 - p) * risk


def _parse_win_rate(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return max(0.0, min(100.0, float(str(value).strip())))
    except (TypeError, ValueError):
        return None


def _latest_closed_bar(kline_frame: Any) -> Any | None:
    """Return K1 (newest closed bar) from a snapshot frame."""
    bars = getattr(kline_frame, "bars", None) if kline_frame is not None else None
    if not bars:
        return None
    for bar in bars:
        if int(getattr(bar, "seq", 0) or 0) == 1 and bool(getattr(bar, "closed", True)):
            return bar
    for bar in bars:
        if bool(getattr(bar, "closed", True)):
            return bar
    return None


def k1_stop_invalidated_reason(
    decision: dict[str, Any],
    kline_frame: Any,
) -> str | None:
    """Return a reason when K1 has already traded through the stop (any order type)."""
    bar = _latest_closed_bar(kline_frame)
    if bar is None:
        return None
    try:
        sl = float(decision.get("stop_loss_price"))
    except (TypeError, ValueError):
        return None
    from pa_agent.util.price_tick import infer_price_tick_from_frame

    tick = infer_price_tick_from_frame(kline_frame) or 0.0
    long = is_long_direction(decision.get("order_direction"))
    k_low = float(bar.low)
    k_high = float(bar.high)
    if long is True and k_low <= sl + tick:
        return (
            f"K1 low {k_low:.6g} already at/below stop {sl:.6g}; "
            "plan invalid — order_type=不下单"
        )
    if long is False and k_high >= sl - tick:
        return (
            f"K1 high {k_high:.6g} already at/above stop {sl:.6g}; "
            "plan invalid — order_type=不下单"
        )
    return None


def validate_limit_order_k1_freshness(
    decision: dict[str, Any],
    kline_frame: Any,
    *,
    bar_analysis: dict[str, Any] | None = None,
) -> list[str]:
    """Reject stale limit orders that K1 has already traded through."""
    if decision.get("order_type") != "限价单":
        return []

    try:
        entry = float(decision.get("entry_price"))
        sl = float(decision.get("stop_loss_price"))
    except (TypeError, ValueError):
        return []

    bar = _latest_closed_bar(kline_frame)
    if bar is None:
        return []

    from pa_agent.util.price_tick import infer_price_tick_from_frame

    tick = infer_price_tick_from_frame(kline_frame) or 0.0
    k_high = float(bar.high)
    k_low = float(bar.low)
    k_close = float(bar.close)
    long = is_long_direction(decision.get("order_direction"))

    pending_planned = False
    if isinstance(bar_analysis, dict):
        entry_bar = bar_analysis.get("entry_bar")
        if isinstance(entry_bar, dict):
            freshness = str(entry_bar.get("freshness", "") or "").strip().lower()
            strength = str(entry_bar.get("strength", "") or "").strip().lower()
            pending_planned = (
                freshness == "pending"
                or strength == "not_triggered"
                or entry_bar.get("bar") is None
            )

    errors: list[str] = []
    if long is True:
        if pending_planned:
            # Planned buy limit: entry must stay below market close (waiting for dip).
            if k_close < entry - tick:
                errors.append(
                    f"limit long (planned): K1 close {k_close:.6g} is below entry {entry:.6g}; "
                    "reprice entry or 不下单"
                )
        else:
            if k_low <= entry + tick:
                errors.append(
                    f"limit long: K1 low {k_low:.6g} already touched/below entry {entry:.6g}; "
                    "pending buy limit is stale — use 市价单, reprice, or 不下单"
                )
            if k_close < entry - tick:
                errors.append(
                    f"limit long: K1 close {k_close:.6g} is below entry {entry:.6g}; "
                    "do not keep a buy limit above market without repricing"
                )
    elif long is False:
        if pending_planned:
            if k_close > entry + tick:
                errors.append(
                    f"limit short (planned): K1 close {k_close:.6g} is above entry {entry:.6g}; "
                    "reprice entry or 不下单"
                )
        else:
            if k_high >= entry - tick:
                errors.append(
                    f"limit short: K1 high {k_high:.6g} already reached/exceeded entry {entry:.6g}; "
                    "pending sell limit is stale — use 市价单, reprice, or 不下单"
                )
            if k_close > entry + tick:
                errors.append(
                    f"limit short: K1 close {k_close:.6g} is above entry {entry:.6g}; "
                    "do not keep a sell limit below market without repricing"
                )
    stop_reason = k1_stop_invalidated_reason(decision, kline_frame)
    if stop_reason:
        errors.append(stop_reason)

    return errors


def validate_take_profit_2_geometry(
    decision: dict[str, Any],
    *, allow_single_target: bool = False,
) -> list[str]:
    """Ensure TP2 is beyond TP1 in the profit direction (no RR cap on TP2)."""
    entry = decision.get("entry_price")
    tp1 = decision.get("take_profit_price")
    tp2 = decision.get("take_profit_price_2")
    sl = decision.get("stop_loss_price")
    direction = decision.get("order_direction")

    # TP2 is optional at the model layer. When it is missing or not a finite
    # number but TP1 is valid, fill TP2 with TP1 so a valid single-target plan
    # is not rejected for a missing extension target.
    if not _finite_positive(tp2) and _finite_positive(tp1):
        decision["take_profit_price_2"] = tp1
        decision["target_2_source"] = "same_as_target_1_compatibility"
        tp2 = tp1
        allow_single_target = True

    try:
        e = float(entry)
        t1 = float(tp1)
        t2 = float(tp2)
        s = float(sl)
    except (TypeError, ValueError):
        return ["decision.take_profit_price_2: required finite number when placing an order"]

    long = is_long_direction(direction)
    if (allow_single_target and decision.get("target_2_source") == "same_as_target_1_compatibility"
            and t1 == t2 and ((long is True and s < e < t1) or (long is False and t1 < e < s))):
        return []
    if long is True:
        if not (s < e < t1 < t2):
            return [
                "decision.take_profit_price_2: long plan requires "
                "stop < entry < take_profit_price < take_profit_price_2"
            ]
    elif long is False:
        if not (t2 < t1 < e < s):
            return [
                "decision.take_profit_price_2: short plan requires "
                "take_profit_price_2 < take_profit_price < entry < stop"
            ]
    else:
        if t1 > e and t2 <= t1:
            return [
                "decision.take_profit_price_2: must be above take_profit_price for long geometry"
            ]
        if t1 < e and t2 >= t1:
            return [
                "decision.take_profit_price_2: must be below take_profit_price for short geometry"
            ]

    return []


def validate_order_trade_metrics(
    decision: dict[str, Any],
    *,
    decision_stance: str | None = None,
    kline_frame: Any = None,
    bar_analysis: dict[str, Any] | None = None,
    apply_rr_cap_adjustment: bool = True,
    risk_settings: Any = None,
    allow_single_target: bool = False,
    stage1_json: dict[str, Any] | None = None,
) -> list[str]:
    """Validate entry/TP/SL geometry, RR floor, and trader equation for live orders.

    ``risk_settings`` 提供可配置的 ``min_rr`` / ``max_tp1_rr``；缺省回退模块
    常量（1.0 / 1.0），与改造前行为一致。
    """
    order_type = decision.get("order_type")
    if order_type not in ("限价单", "突破单", "市价单"):
        return []

    entry = decision.get("entry_price")
    tp = decision.get("take_profit_price")
    sl = decision.get("stop_loss_price")
    direction = decision.get("order_direction")
    rr = compute_risk_reward(entry, tp, sl, direction)
    if rr is None:
        return [
            "decision prices: entry/stop/target must form a valid long (sl<entry<tp) "
            "or short (tp<entry<sl) trade with positive risk and reward"
        ]

    errors: list[str] = []
    ratio = float(rr["ratio"])
    risk = float(rr["risk"])
    reward = float(rr["reward"])
    min_rr = min_risk_reward_ratio(decision_stance, risk_settings=risk_settings)

    min_risk = min_stop_risk_required(risk_settings=risk_settings, kline_frame=kline_frame)
    if min_risk > 0:
        med = None
        atr_v = None
        if kline_frame is not None and getattr(kline_frame, "bars", None):
            bars_nf = list(kline_frame.bars)
            if bars_nf:
                bars_asc = list(reversed(bars_nf))
                med = median_bar_range(bars_asc, len(bars_asc) - 1)
                atr_v = atr14_at_index(bars_asc, len(bars_asc) - 1)
        tight_msg = stop_risk_too_tight_message(
            risk, min_risk, atr=atr_v, median_range=med
        )
        if tight_msg:
            errors.append(tight_msg)
            return errors

    if apply_rr_cap_adjustment:
        adjust_decision_stop_for_tp1_rr_cap(
            decision, kline_frame=kline_frame, risk_settings=risk_settings
        )
        entry = decision.get("entry_price")
        tp = decision.get("take_profit_price")
        sl = decision.get("stop_loss_price")
        rr = compute_risk_reward(entry, tp, sl, direction)
        if rr is None:
            return errors + [
                "decision prices: invalid geometry after stop adjustment"
            ]
        ratio = float(rr["ratio"])
        risk = float(rr["risk"])
        reward = float(rr["reward"])

    if ratio < min_rr:
        if adjust_decision_tp1_for_min_rr(
            decision,
            kline_frame=kline_frame,
            stage1_json=stage1_json,
            risk_settings=risk_settings,
            decision_stance=decision_stance,
        ):
            entry = decision.get("entry_price")
            tp = decision.get("take_profit_price")
            sl = decision.get("stop_loss_price")
            rr = compute_risk_reward(entry, tp, sl, direction)
            if rr is not None:
                ratio = float(rr["ratio"])
                risk = float(rr["risk"])
                reward = float(rr["reward"])
    if ratio < min_rr:
        errors.append(
            f"decision prices: risk_reward {rr['ratio_text']} is below minimum "
            f"{min_rr:.2f}:1 for this stance; adjust take_profit/stop_loss or set "
            "order_type=不下单 with 10.3=否"
        )

    max_rr = max_risk_reward_ratio(risk_settings)
    if max_rr is not None and ratio > max_rr + 1e-9:
        errors.append(
            f"decision prices: risk_reward {rr['ratio_text']} exceeds maximum "
            f"{max_rr:.2f}:1 for TP1 after stop adjustment; set order_type=不下单 "
            "with 10.3=否"
        )

    win_rate = _parse_win_rate(decision.get("estimated_win_rate"))
    if win_rate is None:
        errors.append(
            "decision.estimated_win_rate: required integer 0–100 when placing an order"
        )
    elif not passes_trader_equation(win_rate, risk, reward):
        ev = win_rate / 100.0 * reward - (1.0 - win_rate / 100.0) * risk
        errors.append(
            f"decision prices: trader equation fails at {win_rate:.0f}% win rate "
            f"(risk={risk:.4g}, reward={reward:.4g}, expectancy≈{ev:.4g}); "
            "10.3 must be 否 and order_type=不下单 unless prices are fixed"
        )

    if kline_frame is not None:
        errors.extend(
            validate_limit_order_k1_freshness(
                decision, kline_frame, bar_analysis=bar_analysis
            )
        )

    errors.extend(validate_take_profit_2_geometry(decision, allow_single_target=allow_single_target))

    return errors
