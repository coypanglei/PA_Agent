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
    vol_rank_window: int = 480  # trailing bars for ATR-percentile (5 days of M15)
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
    # >0 also fades a reclaim after 2..N consecutive closes outside a zone taken from
    # the snapshot at the last close before the break, with at least one with-break
    # body among them. Those signals keep setup="failed_breakout". 0 = off.
    followed_max_bars: int = 0


class BreakoutRetestParams(SetupCommon):
    regimes: list[str] = Field(default_factory=lambda: ["trend_up", "trend_down", "transition", "spike_up", "spike_down"])
    breakout_body_atr: float = 1.0
    lookback: int = 10
    retest_atr: float = 0.2


class SqueezeBreakoutParams(SetupCommon):
    enabled: bool = False
    regimes: list[str] = Field(default_factory=list)
    box_bars: int = 4
    box_max_atr: float = 0.65
    target_box_mult: float = 1.5
    sl_buffer_atr: float = 0.05


class SetupParams(_M):
    entry_valid_bars: int = 2
    min_stop_atr: float = 0.5
    min_stop_action: Literal["widen", "skip"] = "widen"  # structural stop closer than the floor
    max_stop_atr: float = 3.0
    squeeze_breakout: SqueezeBreakoutParams = Field(default_factory=SqueezeBreakoutParams)
    trend_pullback: TrendPullbackParams = Field(default_factory=TrendPullbackParams)
    range_fade: RangeFadeParams = Field(default_factory=RangeFadeParams)
    failed_breakout: FailedBreakoutParams = Field(default_factory=FailedBreakoutParams)
    breakout_retest: BreakoutRetestParams = Field(default_factory=BreakoutRetestParams)


class ExitParams(_M):
    tp1_r: float = 1.0
    tp1_frac: float = 0.5
    tp_remote_r: float = 3.0
    # Staged ladder (v035): optional extra partials at tp2_r / tp3_r. The remaining
    # runner keeps tp_remote_r as its target. 0 disables that stage.
    tp2_r: float = 0.0
    tp2_frac: float = 0.0
    tp3_r: float = 0.0
    tp3_frac: float = 0.0
    be_after_tp1: bool = True
    be_offset_r: float = 0.0
    # Pre-TP1 protection: once the favourable excursion reaches the trigger, stop -> entry + pre_be_lock_r * R.
    # progress = fraction of the entry->TP1 distance; r = multiples of initial risk; atr = signal-bar ATR multiples;
    # price = absolute price distance.
    pre_be: Literal["off", "progress", "r", "atr", "price"] = "off"
    pre_be_trigger: float = 0.8
    pre_be_lock_r: float = 0.0
    # ATR-adaptive pre-TP1 lock: when > 0 it takes precedence over pre_be_lock_r and
    # puts the stop pre_be_lock_atr ATR *adverse* to the fill (a soft loss cap).
    # The point is that a fixed R lock lands at a different price distance on every
    # trade, so the same -0.3R is generous on a 6-ATR stop and brutal on a 2-ATR one.
    pre_be_lock_atr: float = 0.0
    # Skip the pre-TP1 lock for positions whose initial stop is WIDER than this many
    # ATR (0 = off). The downtrend-wide module re-stops longs to 6 ATR precisely so a
    # bounce has room; cutting those at pre_be_lock_r would defeat the widening.
    pre_be_skip_stop_atr: float = 0.0
    # Ratchet stops that follow ``best`` tick by tick, as fractions of the entry->TP1 distance (0 = off).
    # Before TP1 the ratchet runs only once pre_be has armed; after TP1 it runs on the runner.
    pre_trail_gap: float = 0.0
    post_trail_gap: float = 0.0
    trail_min_step: float = 0.05  # smallest ratchet move worth a broker modify, same units
    # Ratchet tiers keyed on how far the trade has run (in R), not on partial fills:
    # once best >= trail_tier2_r the runner trails with post_trail_gap_tp2, and at
    # trail_tier3_r it switches to post_trail_gap_tp3. None = keep post_trail_gap.
    trail_tier2_r: float = 2.0
    trail_tier3_r: float = 3.0
    post_trail_gap_tp2: float | None = None
    post_trail_gap_tp3: float | None = None
    trail: Literal["none", "swing", "atr"] = "swing"
    trail_atr_mult: float = 2.0
    trail_buffer_atr: float = 0.1
    # Scale the runner trail gap by how unusual the current ATR is.
    # Liquidity Hunters: ATR ranks the next 8h range with IC 0.66 (replicated here),
    # and 30% of trades exit on the trail, so the trail width -- not the remote
    # target -- is where anticipated magnitude should carry through.
    # 0 disables; 200 = rolling-median window.
    # Chandelier exit: stop N x ATR from the extreme since fill (0 disables).
    chandelier_atr: float = 0.0
    # MFE give-back exit: once the trade peaks past mfe_arm_r, leave when the close
    # gives back mfe_giveback_frac of that peak (0 disables).
    mfe_arm_r: float = 0.0
    mfe_giveback_frac: float = 0.0
    trail_gap_atr_scale: int = 0
    trail_gap_scale_lo: float = 0.7
    trail_gap_scale_hi: float = 1.5
    max_bars_in_trade: int = 0
    # No-progress time exit: if after no_progress_bars the trade has never been
    # no_progress_mfe_r in profit, leave (0 disables). Targets the 100+ trades that
    # stop out inside 4 bars having made almost no favourable excursion.
    no_progress_bars: int = 0
    no_progress_mfe_r: float = 0.5
    # PA p51 §8: once the trade runs struct_arm_r, move the stop outside the last
    # opposite swing (plus struct_buffer_atr * ATR). 0 disables the rule.
    # PA p51 section 8: arm the pre-TP1 lock when the close clears the last
    # opposite swing (structural confirmation) instead of a fixed price distance.
    # 0 disables it; 1 enables it.
    # PA p13: how many counter-attempts the trade may absorb before leaving.
    # Counted from the fill bar, so it is a per-trade event count, not a running state.
    # 0 disables the rule.
    second_attempt_max: int = 0
    pre_be_struct: float = 0.0
    struct_arm_r: float = 0.0
    struct_buffer_atr: float = 0.1

class ReentryParams(_M):
    """Re-place a washed-out trade as a limit order at a better price, same structural stop."""
    enabled: bool = False
    after_trail: bool = False  # also after post-TP1 protective exits (tp1+be / tp1+trail)
    offset_r: float = 0.2  # limit = previous fill improved by offset_r x its initial risk
    max_count: int = 1  # re-entries per original signal
    valid_bars: int = 2
    # Risk multiplier for re-entry orders. 0 = unset (fall back to the always_in sizing
    # rule); >0 overrides it. Re-entries bypass the signal filters by design, so this is
    # the only lever on their size.
    risk_mult: float = 0.0


class SessionParams(_M):
    tz_offset_hours: float = 8.0
    entry_start: str = "07:00"
    entry_end: str = "20:30"
    flat_at: str | None = "21:00"
    # No new entries (or re-entries) on these USD event Beijing calendar days.
    # Values: "nfp" | "fomc" | "cpi". Dates in config/engine/usd_event_days.json.
    skip_events: list[str] = Field(default_factory=list)
    # Skip bars whose local hour is historically quieter than this fraction of average range.
    min_session_mult: float | None = None


class AlwaysInSizingParams(_M):
    """Risk multiplier from the always-in state (course: trade size follows conviction).

    A trade with always_in == 0 is a two-sided / transitional market -- the edge is
    strongest there (v060: 198 trades, exp +0.488R vs +0.294R when always_in already
    agrees with the trade). So size the neutral case up, the with-trend case down.
    """
    enabled: bool = False
    neutral_mult: float = 1.5
    with_mult: float = 0.7
    against_mult: float = 0.5


class PaSizingParams(_M):
    """PA-native sizing (course p03 #10, p35, p46).

    A wide stop takes a smaller initial position; a signal bar closing at the
    extreme with a real body takes more; a trade fighting the always-in side or
    sitting in a dead range takes less.
    """
    enabled: bool = False
    min_mult: float = 0.5
    max_mult: float = 1.5


class RiskParams(_M):
    risk_pct: float = 1.0
    max_total_risk_pct: float = 3.0
    max_daily_loss_pct: float = 4.0
    max_consecutive_losses: int = 4
    max_risk_overshoot_ratio: float = 1.5
    max_concurrent: int = 3
    pa_sizing: PaSizingParams = Field(default_factory=PaSizingParams)
    always_in_sizing: AlwaysInSizingParams = Field(default_factory=AlwaysInSizingParams)
    # "r": every order counts as 1R in the daily/total caps, whatever its lots.
    # "money": an order counts its sized risk / (equity x risk_pct), so a min-lot
    # overshoot uses up more of the caps, and the backtest sizes and rejects at
    # placement like live instead of only in the money view afterwards.
    risk_basis: Literal["r", "money"] = "r"


class CostParams(_M):
    default_spread: float = 0.20
    slippage_atr: float = 0.02
    spread_add: float = 0.0  # stress test: added to every bar's spread (price units)
    commission_per_lot: float = 0.0  # round turn, account currency
    overnight_long_per_lot: float = 0.0  # per broker day, negative is income
    overnight_short_per_lot: float = 0.0


class LlmParams(_M):
    context: Literal["off", "cached", "live"] = "off"
    veto: Literal["off", "cached", "live"] = "off"
    tp1: Literal["off", "cached", "live"] = "off"
    prompt_version: str = "v2"
    # Fields from context JSON that actually filter trades, e.g. ["day_type"] or ["day_type","bias"].
    use: list[str] = Field(default_factory=list)


class AtrFloorParams(_M):
    """Absolute ATR floor: skip setups when gold ranges too little to pay the spread.

    The percentile gate (vol_state) is relative and cannot see a whole low-volatility era;
    this one is absolute, so 2009-2020 (ATR ~1.8) is skipped while 2021-2026 (ATR ~6) trades.
    """
    enabled: bool = False
    min_atr: float = 3.0
    # Floor as a multiple of the traded spread. Gold 3.0/0.2 = 15x and BTC 150/~10 = 15x,
    # so one k covers both; takes precedence over min_atr when > 0.
    spread_mult: float = 0.0
    # Alternative admission path: in a low-ATR era, still trade when the current ATR is
    # expanding relative to its own recent window (vol_rank >= this). 0 disables the path.
    # ATR absolute says 'this era cannot pay the spread'; vol_rank says 'the range is
    # expanding right now'. Either is enough to have room; neither is a forecast.
    or_vol_rank: float = 0.0
    # Trades admitted through the or_vol_rank path sit below the absolute floor. The
    # floor is a statement about the *cost* the range can carry, so a below-floor trade
    # is taken at a smaller risk: mult = clip(ATR / min_atr, below_risk_lo, 1.0).
    # 0 disables. Same PA logic as 'a wide stop means a small position' (p03 #10),
    # applied to the range rather than the stop.
    below_risk_lo: float = 0.0
    # Rotation requirement for the below-floor path. A low-ATR range only pays when
    # price is actually rotating around the EMA (two-sided market): ema_crosses counts
    # EMA crossings over range_lookback bars. Overlapping bars without crossings are a
    # one-sided drift, where fading a trend is a skunk stop (p13/p36). 0 disables.
    below_ema_crosses_min: int = 0
    # Same idea from the other side: share of the last side_lookback bars closing above
    # the EMA. A range spends time on both sides, so this should not be extreme.
    # 0 disables; otherwise the path requires below_ema_above_min <= frac <= max.
    below_above_ema_min: float = 0.0
    below_above_ema_max: float = 1.0


class AtrSetupSwitchParams(_M):
    """Switch enabled setups by absolute ATR: low-vol vs high-vol regimes.

    Below `atr_below` only `low_vol_setups` may fire; at/above it only
    `high_vol_setups`. Empty list = no restriction for that branch.
    """
    enabled: bool = False
    atr_below: float = 3.0
    low_vol_setups: list[str] = Field(default_factory=list)
    high_vol_setups: list[str] = Field(default_factory=list)


class SpreadGateParams(_M):
    """Live spread guard: skip signals when the quoted spread blows out.

    In backtest the spread column is usually 0; when `use_default_when_missing`
    is true the configured default_spread is used so the gate is testable.
    """
    enabled: bool = False
    max_spread: float = 0.0        # price units; 0 = off
    max_spread_atr: float = 0.0    # spread as a fraction of ATR; 0 = off
    use_default_when_missing: bool = False
    setups: list[str] = Field(default_factory=list)  # empty = all setups


class PaRangeGateParams(_M):
    """Range gate: block an overlapping-bar setup only when the range is dead.

    p13 #6 / p36 #8 stand aside when the bars all overlap, but p03 #12 shows a big
    signal bar inside the range still gets faded -- so an ACTIVE overlapping range
    stays tradable. This gate separates the two.
    """
    enabled: bool = False
    max_overlap: float = 0.69
    exempt_vol_rank: float = 0.7
    min_range_atr: float = 0.0


class PaGateParams(_M):
    """PA-native tradability gate: structural words instead of ATR percentiles.

    p13 #6 when every recent bar overlaps, closes get faded by the other side;
    p36 #8 in a tight range wait for the breakout instead of scalping inside it.
    """
    enabled: bool = False
    max_overlap: float = 1.0          # block when the rolling bar overlap exceeds this
    min_range_atr: float = 0.0         # block when the rolling range height is below this
    min_ema_spread_atr: float = 0.0    # block when price hugs the EMA this closely


class VolStateParams(_M):
    """Volatility-state gate: trade only when ATR percentile is above a floor."""
    enabled: bool = False
    min_vol_rank: float = 0.33
    setups: list[str] = Field(default_factory=list)


class KellyGateParams(_M):
    """Veto signals while trailing realised Kelly <= min_kelly."""
    enabled: bool = False
    window: int = 80
    min_kelly: float = 0.03
    min_samples: int = 40


class BosStateParams(_M):
    """Break-of-structure freshness gate."""
    enabled: bool = False
    max_bars_since: int = 5


class VrStateParams(_M):
    """Variance-ratio gate: require trend memory (VR >= floor)."""
    enabled: bool = False
    k: int = 8
    window: int = 200
    min_vr: float = 0.84
    setups: list[str] = Field(default_factory=list)  # empty = all setups


class H1AlignParams(_M):
    """H1 always-in alignment: fade only with the completed H1 leg, not against it.

    Al Brooks: a fade bets against the current leg, so it needs that leg to be a
    pullback inside a bigger move. `always_in` says this on M15; this gate says
    it one timeframe up, reading only completed H1 bars rebuilt from M15.
    """
    enabled: bool = False
    ma_span: int = 20                     # H1 bars for the reference average
    ma_type: str = "sma"                  # sma | ema (Brooks' always-in uses the 20-bar EMA)
    mode: str = "with_trend"              # with_trend | counter_trend | either
    setups: list[str] = Field(default_factory=lambda: ["range_fade", "failed_breakout"])
    rsi_span: int = 14
    rsi_lo_long: float | None = None      # optional band on the completed H1 RSI
    rsi_hi_long: float | None = None
    rsi_lo_short: float | None = None
    rsi_hi_short: float | None = None
    max_abs_z: float = 0.0                # 0 = off; else block |z| above this
    # Regimes where a counter-trend fade is still valid (Brooks: in a trading
    # range both sides are tradable, the range edge IS the with-trend entry).
    exempt_regimes: list[str] = Field(default_factory=list)


class BigCycleParams(_M):
    """Causal time-decay per-setup expectancy gate (v006)."""
    enabled: bool = False
    lookback_days: float = 30.0
    min_samples: int = 30
    min_expectancy_r: float = 0.0
    htf_enabled: bool = False
    htf_slope_min: float = 0.0095
    htf_range_max: float | None = None
    htf_setups: list[str] = Field(default_factory=lambda: ["range_fade"])
    # Symmetric mode: gate on |slope| >= htf_slope_min instead of slope >= htf_slope_min.
    htf_symmetric: bool = False
    # Block shorts while the weekly slope is negative (fade-short in a down week loses).
    htf_block_short_in_down: bool = False
    # Daily trend strength: require |close - EMA(span)| / EMA >= this fraction.
    daily_strength_min: float | None = None
    daily_ema_span: int = 20
    # Per-side slope thresholds (v032). When set, override htf_slope_min for that side:
    # longs need the stronger trend, shorts the weaker one. Backtest 2021-2026 @4000U:
    # long 0.02 / short 0.0095 -> exp +0.192R, +195.8%, DD 9.8% (vs symmetric +204.0%/11.2%).
    htf_slope_min_long: float | None = None
    htf_slope_min_short: float | None = None
    # Downtrend module (v033): while the weekly slope is negative, trade only longs
    # and widen their stop to dw_stop_atr. Backtest 2021-2026: exp +0.098R on 202
    # trades, but 2024/2025 have zero samples, so it ships disabled.
    downtrend_wide_long: bool = False
    # v058 variant: keep the downtrend wide-stop module but allow shorts too
    # (removes the weekly long-only restriction; shorts keep their normal stop).
    dw_allow_shorts: bool = False
    dw_stop_atr: float = 8.0
    # Only arm the downtrend module when the weekly slope is at or below this value.
    # Between dw_slope_max and the side threshold the module stands aside (no trade),
    # which keeps the 0~0.0095 "death zone" out of both branches. None = arm at the
    # side threshold (previous behaviour).
    dw_slope_max: float | None = None
    # Refuse to arm the downtrend module when the weekly slope is *deeper* than this
    # (a crash leg, not a drift). Backtest 2021-2026: slopes below -0.035 were 18
    # trades at -0.23R each; blocking them lifts total R 158.3 -> 162.4 with no
    # other change. None = no floor (previous behaviour).
    dw_slope_min: float | None = None


class PatternGateParams(_M):
    """Pattern-rule gate: veto setups whose rule-ledger state is negative-expectancy.

    Rules are evaluated causally on the prefix ending at the signal bar; see
    pa_engine/setups/pattern_gate.py. OFF by default.
    """
    enabled: bool = False
    block: list[str] = Field(default_factory=list)  # "RULE_ID:STATUS" or "RULE_ID:STATUS:side"
    lookback: int = 60
    swing_n: int = 3
    tol_atr: float = 0.5


class RegimeSwitchParams(_M):
    """Relax the selective gates while the market is in a strong one-way bull.

    Diagnosis at the real 0.31 spread: 2024-2026 (a one-way gold bull) rewards
    trading everything -- v049 makes +305% there but +1.3% over 17.7 years,
    because its missing ATR floor loses 139.6R across 2009-2023. A single static
    configuration therefore has to pick a side. This switch instead reads the
    regime causally (weekly EMA slope of the completed week) and drops the two
    gates that cost the most in a bull, while leaving the defensive book intact
    everywhere else.
    """
    enabled: bool = False
    # Arm the relaxed branch when the weekly EMA slope (fraction of price over 4
    # weeks, the same measure downtrend_wide/WeeklyTrendFilter use) exceeds this.
    bull_slope_min: float = 0.0
    bull_slope_span: int = 20
    # What to relax in the bull branch.
    relax_atr_floor: bool = True
    relax_h1_align: bool = True
    relax_vr: bool = False
    # When relaxing a gate, use this instead of switching it fully off.
    bull_atr_floor: float = 0.0
    bull_h1_mode: str = "either"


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
    big_cycle: BigCycleParams = Field(default_factory=BigCycleParams)
    vol_state: VolStateParams = Field(default_factory=VolStateParams)
    pa_gate: PaGateParams = Field(default_factory=PaGateParams)
    pa_range_gate: PaRangeGateParams = Field(default_factory=PaRangeGateParams)
    atr_floor: AtrFloorParams = Field(default_factory=AtrFloorParams)
    vr_state: VrStateParams = Field(default_factory=VrStateParams)
    h1_align: H1AlignParams = Field(default_factory=H1AlignParams)
    bos_state: BosStateParams = Field(default_factory=BosStateParams)
    kelly_gate: KellyGateParams = Field(default_factory=KellyGateParams)
    regime_switch: RegimeSwitchParams = Field(default_factory=RegimeSwitchParams)
    atr_setup_switch: AtrSetupSwitchParams = Field(default_factory=AtrSetupSwitchParams)
    spread_gate: SpreadGateParams = Field(default_factory=SpreadGateParams)
    pattern_gate: PatternGateParams = Field(default_factory=PatternGateParams)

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
