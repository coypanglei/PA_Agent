"""Causal two-scale PA observer. Thresholds are research hypotheses, not course rules.

Only closed bars may be supplied. Two complete structural passes are made, then
one forward state-machine pass. No trading, settings, IO or external data access.
"""
from dataclasses import dataclass, field
from math import isfinite
import pandas as pd
from .structural import StructuralConfig, annotate_structure


@dataclass(frozen=True)
class ContextConfig:
    fast: StructuralConfig = field(default_factory=lambda: StructuralConfig(
        reversal_atr=0.8, min_pivot_bars=1))
    slow: StructuralConfig = field(default_factory=lambda: StructuralConfig(
        reversal_atr=2.5, min_pivot_bars=3))
    acceptance_bars: int = 2
    boundary_buffer_atr: float = 0.1
    broad_depth: float = 0.33
    neutral_depth: float = 0.70
    broad_bars: int = 4
    neutral_opposite_legs: int = 2

    def __post_init__(self):
        if not isinstance(self.fast, StructuralConfig) or not isinstance(self.slow, StructuralConfig):
            raise ValueError('fast and slow must be StructuralConfig')
        if (self.slow.reversal_atr <= self.fast.reversal_atr or
                self.slow.min_pivot_bars < self.fast.min_pivot_bars):
            raise ValueError('slow must have larger reversal and no shorter confirmation')
        for name in ('acceptance_bars', 'broad_bars', 'neutral_opposite_legs'):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError(name + ' must be a positive integer')
        for name in ('boundary_buffer_atr', 'broad_depth', 'neutral_depth'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                raise ValueError(name + ' must be finite and nonnegative')
        if not 0 < self.broad_depth < self.neutral_depth <= 1:
            raise ValueError('require 0 < broad_depth < neutral_depth <= 1')


COLUMNS = ['direction', 'background', 'structure_anchor', 'evidence']
VERSION = 'multiscale_context_v1'


def build_context(frame, config=None):
    """Return index-aligned close-time observations for run_video_entries(context=...).

    direction is a permission (-1/0/1), slow_direction a descriptive bias in
    evidence. Neutral phases always publish permission zero. A local fast break
    never grants opposite permission. No pivot or anchor is backfilled.
    Caller may cache the returned frame for identical immutable input/config.
    """
    c = ContextConfig() if config is None else config
    if not isinstance(c, ContextConfig):
        raise ValueError('config must be ContextConfig')
    # Structural validation applies even to empty inputs.
    fast = annotate_structure(frame, c.fast)
    slow = annotate_structure(frame, c.slow)
    if frame.empty:
        return pd.DataFrame(index=frame.index, columns=COLUMNS).astype(
            {'direction': 'int64', 'structure_anchor': 'float64'})
    bars = frame[['open', 'high', 'low', 'close']].astype(float).to_numpy()
    rows = []
    bias = 0
    phase = 'transition'
    origin = float(bars[0, 3])
    origin_bar = 0
    extreme = origin
    extreme_bar = 0
    pullback_bars = opposite_legs = 0
    latest = {}
    bounds = None
    bound_bar = None
    accepted_side = accepted_count = 0
    protection = None
    last_protection = None
    breakout_level = None
    breakout_gap = False
    for i, (fr, sr) in enumerate(zip(fast.itertuples(), slow.itertuples())):
        op, hi, lo, close = bars[i]
        changes = []
        new_protection = None
        broken = False
        for event in sr.events:
            kind = event['kind']
            if kind == 'pivot_confirmed':
                latest[event['side']] = dict(event)
            elif kind == 'protected_structure_break':
                protection = None
                broken = True
                changes.append('slow_protection_broken')
            elif kind == 'pivot_protected':
                new_protection = dict(sr.protected)
        # Slow pivot bounds are frozen when a neutral episode starts. They do
        # not slide with rolling highs/lows or silently shrink as pivots age.
        if broken or (bounds is None and phase in ('range', 'transition') and len(latest) == 2):
            if bounds is None and len(latest) == 2:
                bounds = tuple(sorted((latest[-1]['price'], latest[1]['price'])))
                bound_bar = i
            phase = 'transition' if broken else 'range'
        if new_protection is not None:
            protection = new_protection
            last_protection = i
            side = protection['side']
            if side != bias:
                bias = side
                origin = float(protection['price'])
                origin_bar = int(protection['pivot_bar'])
                extreme = float(hi if bias == 1 else lo)
                extreme_bar = i
                pullback_bars = opposite_legs = 0
                phase = 'transition'
            changes.append('slow_protection_confirmed')
        # A direction is possible only with a live slow protection. Breaking it
        # first neutralizes; an opposite fast leg alone cannot reverse background.
        if protection is not None:
            bias = int(protection['side'])
        if bias:
            extends = hi > extreme if bias == 1 else lo < extreme
            if extends:
                extreme = float(hi if bias == 1 else lo)
                extreme_bar = i
                pullback_bars = 0
                opposite_legs = 0
            else:
                pullback_bars = i - extreme_bar
            for event in fr.events:
                if event['kind'] == 'leg_confirmed' and event['side'] == -bias:
                    opposite_legs += 1
            span = abs(extreme-origin)
            adverse = max(0., extreme-lo if bias == 1 else hi-extreme)
            depth = adverse/span if span else 0.
        else:
            depth = 0.
        # Consecutive acceptance is outside the SAME frozen slow boundary.
        # Count only after slow protection exists, even if fast broke earlier.
        permitted = 0
        if protection is not None:
            a = float(sr.atr)
            buffer = c.boundary_buffer_atr*a if isfinite(a) else 0.
            edge = (bounds[1] if bias == 1 else bounds[0]) if bounds else None
            outside = edge is None or bias*(close-edge) > buffer
            if outside:
                accepted_count = accepted_count+1 if accepted_side == bias else 1
                accepted_side = bias
            else:
                accepted_count = 0
                accepted_side = 0
            if phase in ('range', 'transition'):
                if accepted_count >= c.acceptance_bars:
                    phase = 'breakout'
                    breakout_level = float(edge) if edge is not None else origin
                    breakout_gap = True
                    changes.append('slow_boundary_accepted')
                    bounds = None
                    bound_bar = None
            if breakout_gap and breakout_level is not None:
                breakout_gap = bool(lo > breakout_level if bias == 1 else hi < breakout_level)
            if phase not in ('range', 'transition'):
                if depth >= c.neutral_depth and opposite_legs >= c.neutral_opposite_legs:
                    phase = 'range'
                    if len(latest) == 2:
                        bounds = tuple(sorted((latest[-1]['price'], latest[1]['price'])))
                        bound_bar = i
                    accepted_count = 0
                    changes.append('deep_repeated_opposite_legs')
                elif pullback_bars:
                    phase = ('broad_channel' if depth >= c.broad_depth or
                             pullback_bars >= c.broad_bars else 'narrow_channel')
                # Once a channel, a fresh high does not automatically create a
                # spike. A renewed confirmed slow protection may restart it.
                elif new_protection is not None:
                    phase = 'breakout'
                if phase not in ('range', 'transition'):
                    permitted = bias
        else:
            accepted_count = accepted_side = 0
            if phase not in ('range', 'transition'):
                phase = 'transition'
        # A neutral frame must still satisfy the video adapter's finite anchor
        # contract. Its fallback is explicitly research-only and never a pivot.
        anchor = float(protection['price']) if protection is not None else origin
        anchor_source = 'slow_protected_pivot' if protection is not None else (
            'known_trend_origin' if bias else 'research_first_close_fallback')
        gaps = tuple(dict(g) for g in sr.active_gaps if g['side'] == bias)
        evidence = dict(version=VERSION, available_bar=i, observation_phase='bar_close',
            index_timestamp_basis='input_preserved', research_thresholds=True,
            slow_direction=bias, slow_structure_trend=int(sr.trend), fast_direction=int(fr.trend),
            slow_protection=None if protection is None else dict(protection),
            protection_confirmed_bar=last_protection, anchor_source=anchor_source,
            trend_origin=origin, trend_origin_bar=origin_bar, trend_age=i-origin_bar,
            trend_extreme=extreme, pullback_bars=pullback_bars,
            pullback_depth_fraction=float(depth), opposite_fast_legs=opposite_legs,
            range_bounds=bounds, range_bounds_known_bar=bound_bar,
            last_slow_high=None if 1 not in latest else dict(latest[1]),
            last_slow_low=None if -1 not in latest else dict(latest[-1]),
            acceptance_count=accepted_count, breakout_level=breakout_level,
            breakout_gap_retained=breakout_gap, retained_microgaps=gaps,
            slow_events=tuple(dict(e) for e in sr.events),
            fast_events=tuple(dict(e) for e in fr.events), changes=tuple(changes))
        rows.append(dict(direction=permitted, background=phase,
                         structure_anchor=anchor, evidence=evidence))
    return pd.DataFrame(rows, columns=COLUMNS, index=frame.index).astype(
        {'direction': 'int64', 'background': 'object', 'structure_anchor': 'float64', 'evidence': 'object'})
