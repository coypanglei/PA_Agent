"""Versioned strategy parameters (config/engine/params/vNNN.json).

Every field has a default so a params file only lists what it changes, but
unknown keys are rejected: a typo must fail loudly, not silently fall back.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]
PARAMS_DIR = ROOT / "config" / "engine" / "params"


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeatureParams(_M):
    atr_period: int = 14
    ema_period: int = 20
    median_range_period: int = 14
    swing_n: int = 3
    signal_close_pos: float = 0.67
    signal_body_ratio: float = 0.4
    signal_min_range_med: float = 0.6
    trend_bar_body_ratio: float = 0.5
    slope_lookback: int = 10
    side_lookback: int = 20
    spike_bars: int = 3
    spike_atr: float = 2.5
    range_lookback: int = 20
    overlap_lookback: int = 10
    hl_reset_bars: int = 30


class RegimeParams(_M):
    trend_slope_atr: float = 0.15
    trend_side_frac: float = 0.7
    range_height_atr: float = 4.0
    range_min_crosses: int = 4
    range_overlap: float = 0.6
    spike_hold_bars: int = 3


class ZoneParams(_M):
    swing_lookback: int = 60
    min_width_atr: float = 0.3
    merge_atr: float = 0.25
    max_per_side: int = 4
    use_swings: bool = True
    use_prev_day: bool = True


class SetupCommon(_M):
    enabled: bool = True
    regimes: list[str] = Field(default_factory=list)
    entry_valid_bars: int | None = None
    sides: list[int] = Field(default_factory=lambda: [1, -1])
    always_in: Literal["any", "not_against", "with"] = "any"


class TrendPullbackParams(SetupCommon):
    regimes: list[str] = Field(default_factory=lambda: ["trend_up", "trend_down", "spike_up", "spike_down"])
    min_count: int = 2
    require_ema_touch: bool = True
    ema_touch_atr: float = 0.3


class RangeFadeParams(SetupCommon):
    regimes: list[str] = Field(default_factory=lambda: ["range"])
    entry_mode: Literal["stop", "limit"] = "stop"
    sl_buffer_atr: float = 0.2


class FailedBreakoutParams(SetupCommon):
    regimes: list[str] = Field(default_factory=lambda: ["range", "transition"])
    min_pierce_atr: float = 0.2
    max_bars: int = 2
    sl_buffer_atr: float = 0.1


class BreakoutRetestParams(SetupCommon):
    regimes: list[str] = Field(default_factory=lambda: ["trend_up", "trend_down", "transition", "spike_up", "spike_down"])
    breakout_body_atr: float = 1.0
    lookback: int = 10
    retest_atr: float = 0.2


class SetupParams(_M):
    entry_valid_bars: int = 2
    min_stop_atr: float = 0.5
    min_stop_action: Literal["widen", "skip"] = "widen"  # structural stop closer than the floor
    max_stop_atr: float = 3.0
    trend_pullback: TrendPullbackParams = Field(default_factory=TrendPullbackParams)
    range_fade: RangeFadeParams = Field(default_factory=RangeFadeParams)
    failed_breakout: FailedBreakoutParams = Field(default_factory=FailedBreakoutParams)
    breakout_retest: BreakoutRetestParams = Field(default_factory=BreakoutRetestParams)


class ExitParams(_M):
    tp1_r: float = 1.0
    tp1_frac: float = 0.5
    tp_remote_r: float = 3.0
    be_after_tp1: bool = True
    be_offset_r: float = 0.0
    # Pre-TP1 protection: once the favourable excursion reaches the trigger, stop -> entry + pre_be_lock_r * R.
    # progress = fraction of the entry->TP1 distance; r = multiples of initial risk; atr = signal-bar ATR multiples;
    # price = absolute price distance.
    pre_be: Literal["off", "progress", "r", "atr", "price"] = "off"
    pre_be_trigger: float = 0.8
    pre_be_lock_r: float = 0.0
    # Ratchet stops that follow ``best`` tick by tick, as fractions of the entry->TP1 distance (0 = off).
    # Before TP1 the ratchet runs only once pre_be has armed; after TP1 it runs on the runner.
    pre_trail_gap: float = 0.0
    post_trail_gap: float = 0.0
    trail_min_step: float = 0.05  # smallest ratchet move worth a broker modify, same units
    trail: Literal["none", "swing", "atr"] = "swing"
    trail_atr_mult: float = 2.0
    trail_buffer_atr: float = 0.1
    max_bars_in_trade: int = 0


class ReentryParams(_M):
    """Re-place a washed-out trade as a limit order at a better price, same structural stop."""
    enabled: bool = False
    after_trail: bool = False  # also after post-TP1 protective exits (tp1+be / tp1+trail)
    offset_r: float = 0.2  # limit = previous fill improved by offset_r x its initial risk
    max_count: int = 1  # re-entries per original signal
    valid_bars: int = 2


class SessionParams(_M):
    tz_offset_hours: float = 8.0
    entry_start: str = "07:00"
    entry_end: str = "20:30"
    flat_at: str | None = "21:00"
    # No new entries (or re-entries) on these USD event Beijing calendar days.
    # Values: "nfp" | "fomc" | "cpi". Dates in config/engine/usd_event_days.json.
    skip_events: list[str] = Field(default_factory=list)


class RiskParams(_M):
    risk_pct: float = 1.0
    max_total_risk_pct: float = 3.0
    max_daily_loss_pct: float = 4.0
    max_consecutive_losses: int = 4
    max_risk_overshoot_ratio: float = 1.5
    max_concurrent: int = 3


class CostParams(_M):
    default_spread: float = 0.20
    slippage_atr: float = 0.02


class LlmParams(_M):
    context: Literal["off", "cached", "live"] = "off"
    veto: Literal["off", "cached", "live"] = "off"
    tp1: Literal["off", "cached", "live"] = "off"
    prompt_version: str = "v2"
    # Fields from context JSON that actually filter trades, e.g. ["day_type"] or ["day_type","bias"].
    use: list[str] = Field(default_factory=list)


class Params(_M):
    version: str
    parent: str | None = None
    note: str = ""
    symbol: str = "XAUUSD"
    timeframe: str = "M15"
    features: FeatureParams = Field(default_factory=FeatureParams)
    regime: RegimeParams = Field(default_factory=RegimeParams)
    zones: ZoneParams = Field(default_factory=ZoneParams)
    setups: SetupParams = Field(default_factory=SetupParams)
    exits: ExitParams = Field(default_factory=ExitParams)
    reentry: ReentryParams = Field(default_factory=ReentryParams)
    session: SessionParams = Field(default_factory=SessionParams)
    risk: RiskParams = Field(default_factory=RiskParams)
    costs: CostParams = Field(default_factory=CostParams)
    llm: LlmParams = Field(default_factory=LlmParams)

    def sha(self) -> str:
        """Hash of the fully-resolved parameters (defaults included), minus labels."""
        d = self.model_dump(exclude={"version", "parent", "note"})
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]


def resolve_params_path(ref: str | Path) -> Path:
    p = Path(ref)
    if p.suffix == ".json" and p.exists():
        return p
    cand = PARAMS_DIR / f"{ref}.json"
    if cand.exists():
        return cand
    raise FileNotFoundError(f"params not found: {ref}")


def load_params(ref: str | Path) -> Params:
    path = resolve_params_path(ref)
    return Params.model_validate(json.loads(path.read_text(encoding="utf-8")))


def parse_overrides(items: list[str]) -> dict[str, object]:
    """["exits.tp1_r=1.5", "exits.trail=atr"] -> {"exits.tp1_r": 1.5, "exits.trail": "atr"}."""
    out: dict[str, object] = {}
    for item in items or []:
        key, raw = item.split("=", 1)
        try:
            out[key] = json.loads(raw)
        except json.JSONDecodeError:
            out[key] = raw
    return out


def apply_cli_overrides(params: Params, items: list[str]) -> Params:
    if not items:
        return params
    p = with_overrides(params, parse_overrides(items))
    return p.model_copy(update={"version": params.version + "+" + ",".join(items)})


def with_overrides(params: Params, overrides: dict[str, object]) -> Params:
    """Return a copy with dotted-path overrides, e.g. {"exits.tp1_r": 1.5}."""
    d = params.model_dump()
    for key, value in overrides.items():
        node = d
        parts = key.split(".")
        for part in parts[:-1]:
            if part not in node:
                raise KeyError(f"unknown param path: {key}")
            node = node[part]
        if parts[-1] not in node:
            raise KeyError(f"unknown param path: {key}")
        node[parts[-1]] = value
    return Params.model_validate(d)
