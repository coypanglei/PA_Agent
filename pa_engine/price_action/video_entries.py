"""E19 attempt counting and prospective next-bar stop candidates.

Research background and structural anchors are explicit approximations. No calls
of the frozen generate function. Raw OHLC index labels denote bar OPEN times.
"""
from dataclasses import dataclass, field
from math import isfinite
import pandas as pd
from .config import PAConfig
from .features import build_features
from .execution import execute
from .types import PAResult, SIGNAL_COLUMNS, STATE_COLUMNS

VERSION = 'e19_attempts_v1'
EVENT_COLUMNS = ['bar', 'time', 'setup', 'event', 'side', 'attempt_number',
                 'candidate_id', 'available_close', 'evidence', 'rule_ids']


@dataclass(frozen=True)
class VideoEntryConfig:
    # Instrument metadata, never inferred from ATR or decimal precision.
    tick_size: float | None = None
    bar_duration: object = None
    # Research choices, not numeric thresholds stated by E19.
    setup_expiry_bars: int = 12
    structure_lookback: int = 20
    stop_buffer_atr: float = .10
    ema_slope_atr: float = .05
    # E19 196-218 uses the next bar. Longer order lifetimes are unsupported.
    order_lifetime_bars: int = 1
    pa_config: PAConfig = field(default_factory=PAConfig)

    def __post_init__(self):
        if self.tick_size is not None and (isinstance(self.tick_size, bool) or
                not isinstance(self.tick_size, (float, int)) or
                not isfinite(self.tick_size) or self.tick_size <= 0):
            raise ValueError('tick_size must be positive finite instrument metadata')
        for name in ('setup_expiry_bars', 'structure_lookback'):
            if type(getattr(self, name)) is not int or getattr(self, name) < 1:
                raise ValueError(name + ' must be a positive integer')
        for name in ('stop_buffer_atr', 'ema_slope_atr'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                raise ValueError(name + ' must be finite and nonnegative')
        if type(self.order_lifetime_bars) is not int or self.order_lifetime_bars != 1:
            raise ValueError('E19 next-bar adapter supports order_lifetime_bars=1 only')
        if not isinstance(self.pa_config, PAConfig):
            raise ValueError('pa_config must be PAConfig')
        if self.bar_duration is not None and (pd.isna(pd.Timedelta(self.bar_duration)) or pd.Timedelta(self.bar_duration) <= pd.Timedelta(0)):
            raise ValueError('bar_duration must be positive')


@dataclass
class AttemptAnnotations:
    events: pd.DataFrame
    signals: pd.DataFrame
    states: pd.DataFrame

    def __iter__(self):
        yield self.events
        yield self.signals


def _resolve(frame, config):
    c = VideoEntryConfig() if config is None else config
    if isinstance(c, PAConfig):
        c = VideoEntryConfig(pa_config=c)
    if not isinstance(c, VideoEntryConfig):
        raise ValueError('config must be VideoEntryConfig or PAConfig')
    tick = c.tick_size if c.tick_size is not None else frame.attrs.get('tick_size')
    if isinstance(tick, bool) or not isinstance(tick, (int, float)) or not isfinite(tick) or tick <= 0:
        raise ValueError('Supply actual instrument tick_size in config or frame.attrs')
    duration = c.bar_duration if c.bar_duration is not None else frame.attrs.get('bar_duration')
    duration = None if duration is None else pd.Timedelta(duration)
    if duration is not None and (pd.isna(duration) or duration <= pd.Timedelta(0)):
        raise ValueError('bar_duration must be positive')
    return c, float(tick), duration


def annotate_attempts(frame, context=None, config=None):
    """Return events, all prospective candidate signals, and close-time states.

    Context must align exactly to frame.index and supply direction (-1, 0, 1).
    Optional background and structure_anchor are observations available at that
    row's close. The caller owns the causality of supplied external context.
    Defaults use a sticky EMA-slope direction, an explicit research approximation.
    Every signal is emitted at its own bar close, including untriggered candidates
    and the final input bar. Actual attempts use strict adjacent high/low crosses,
    independent of candle color and independent of execution/position status.
    """
    c, tick, duration = _resolve(frame, config)
    f = build_features(frame, c.pa_config.features)
    if context is not None:
        if not isinstance(context, pd.DataFrame) or not context.index.equals(f.index) or 'direction' not in context:
            raise ValueError('context must exactly align and include direction')
        if not context.columns.is_unique or context.direction.map(lambda x: isinstance(x, bool)).any() or not context.direction.isin([-1, 0, 1]).all():
            raise ValueError('context direction must contain only -1, 0, 1')
        if 'structure_anchor' in context and not context.structure_anchor.map(lambda x: isinstance(x, (float, int)) and isfinite(x)).all():
            raise ValueError('structure_anchor must contain finite prices')
    events, signals, states = [], [], []
    direction, trend_extreme, anchor = 0, None, None
    count, active, start, running, pending = 0, False, None, False, None

    def log(i, time, event, side, attempt=0, candidate=None, **evidence):
        close = None if duration is None else time + duration
        evidence.update(index_timestamp_basis='bar_open', observation_phase='bar_close',
                        available_close=close, close_time_known=duration is not None)
        events.append(dict(bar=i, time=time, setup='video_second_entry', event=event,
                           side=side, attempt_number=attempt, candidate_id=candidate,
                           available_close=close, evidence=evidence,
                           rule_ids=('E19.' + event.upper(),)))

    for i, (time, r) in enumerate(f.iterrows()):
        prev = None if i == 0 else f.iloc[i-1]
        # Resolve only instructions and count state that existed before this bar.
        cross = bool(direction and prev is not None and
                     (r.high > prev.high if direction == 1 else r.low < prev.low))
        if active and cross and not running:
            count += 1
            running = True
            log(i, time, 'attempt_trigger', direction, count,
                None if pending is None else pending['signal_id'],
                reference_bar=i-1, reference_price=float(prev.high if direction == 1 else prev.low),
                actual_price=float(r.high if direction == 1 else r.low),
                order_level_reached=bool(pending is not None and
                    (r.high >= pending['entry'] if direction == 1 else r.low <= pending['entry'])),
                intrabar_time_unknown=True)
        elif active and running and not cross:
            running = False
            log(i, time, 'pause', direction, count, equality_is_pause=True)
        if pending is not None:
            reached = r.high >= pending['entry'] if pending['side'] == 1 else r.low <= pending['entry']
            log(i, time, 'candidate_trigger' if reached else 'candidate_expired',
                pending['side'], pending['attempt_number'], pending['signal_id'],
                entry=pending['entry'], expiry_bar=pending['expiry_bar'],
                execution_fill_not_implied=True)
            pending = None

        if context is None:
            proposed = direction
            if pd.notna(r.ema_slope):
                if r.ema_slope > c.ema_slope_atr:
                    proposed = 1
                elif r.ema_slope < -c.ema_slope_atr:
                    proposed = -1
            background = 'ema_trend_research' if proposed else 'transition'
        else:
            proposed = int(context.iloc[i].direction)
            background = str(context.iloc[i].get('background', 'supplied_context'))
        reset = None
        if proposed != direction:
            reset = 'context_change'
        elif direction and active and i-start > c.setup_expiry_bars:
            reset = 'timeout'
        elif direction and anchor is not None and direction*(r.close-anchor) < 0:
            reset = 'structure_invalidated'
        elif direction and trend_extreme is not None and (
                r.high > trend_extreme if direction == 1 else r.low < trend_extreme):
            reset = 'new_trend_extreme'
        if reset:
            log(i, time, 'reset', direction, count, reason=reset,
                previous_trend_extreme=trend_extreme, previous_anchor=anchor)
            count, active, start, running = 0, False, None, False
            direction = proposed
            trend_extreme = float(r.high if direction == 1 else r.low) if direction else None
            window = f.iloc[max(0, i-c.structure_lookback+1):i+1]
            anchor = float(window.low.min() if direction == 1 else window.high.max()) if direction else None
        if direction and context is not None and 'structure_anchor' in context:
            anchor = float(context.iloc[i].structure_anchor)
        if direction and prev is not None and not reset:
            if not active and not cross:
                active, start, running = True, i, False
                log(i, time, 'pullback_start', direction, anchor=anchor,
                    trend_extreme=trend_extreme)
        # Every paused pullback close can nominate the next attempt. No future
        # bar is inspected to decide whether this signal should exist.
        if active and not running:
            attempt = count+1
            entry = float(r.high+tick if direction == 1 else r.low-tick)
            atr = float(r.atr)
            stop = None if pd.isna(atr) else float(anchor-direction*c.stop_buffer_atr*atr)
            risk = None if stop is None else direction*(entry-stop)
            multiple = c.pa_config.strategy.channel_target_r if background == 'broad_channel' else c.pa_config.strategy.trend_target_r
            target = None if risk is None else entry+direction*risk*multiple
            evidence = dict(attempt_number=attempt, trade_eligible=attempt == 2,
                signal_bar=i, next_active_bar=i+1, available_close=None if duration is None else time+duration,
                index_timestamp_basis='bar_open', observation_phase='bar_close',
                close_time_known=duration is not None, tick_size=tick,
                pullback_start=start, structure_anchor=anchor, trend_extreme=trend_extreme,
                stop_buffer_source='research_ATR', background_source='supplied_context' if context is not None else 'sticky_EMA_research',
                entry_kind='pullback_stop', target_basis='structure_R',
                premise_anchor=anchor, premise_break_level=float(prev.high if direction == 1 else prev.low) if prev is not None else None,
                source_version=VERSION)
            q = dict(signal_id=len(signals), bar=i, time=time, setup='video_second_entry',
                     side=direction, entry=entry, stop=stop, target=target,
                     expiry_bar=i+1, background=background, evidence=evidence,
                     rule_ids=('E19.147_181', 'E19.196_218', 'RESEARCH.STRUCTURAL_STOP'),
                     status='pending', status_reason='', fill_bar=None, initial_risk=risk,
                     attempt_number=attempt, trade_eligible=attempt == 2,
                     available_close=evidence['available_close'])
            signals.append(q)
            pending = q
            log(i, time, 'candidate', direction, attempt, q['signal_id'],
                entry=entry, stop=stop, target=target, expiry_bar=i+1,
                trade_eligible=attempt == 2)
        states.append(dict(bar=i, time=time, background=background, direction=direction,
            candidate='attempt_running' if running else 'pullback' if active else 'trend',
            candidate_count=count, breakout_bar=None, breakout_level=trend_extreme,
            evidence=dict(anchor=anchor, pullback_start=start, active=active,
                          available_close=None if duration is None else time+duration,
                          index_timestamp_basis='bar_open', observation_phase='bar_close'),
            rule_ids=('E19.CAUSAL_ATTEMPTS',)))
    event_frame = pd.DataFrame(events, columns=EVENT_COLUMNS)
    event_frame['candidate_id'] = pd.array(event_frame.candidate_id, dtype='Int64')
    return AttemptAnnotations(event_frame,
        pd.DataFrame(signals, columns=SIGNAL_COLUMNS+['attempt_number', 'trade_eligible', 'available_close']),
        pd.DataFrame(states, columns=STATE_COLUMNS))


def run_video_entries(frame, config=None, *, context=None, video_config=None, close_at_end=False):
    """Independent E19 experiment returning frozen PAResult schema.

    Only prospective second-attempt candidates reach execute. Attempt events
    remain in journal even when cost, risk, or one-position constraints reject an
    order. See VIDEO_ENTRY_RULES for frozen executor replacement limitations.
    """
    if type(close_at_end) is not bool:
        raise ValueError('close_at_end must be bool')
    if isinstance(config, VideoEntryConfig):
        if video_config is not None:
            raise ValueError('supply VideoEntryConfig only once')
        vc = config
    else:
        if config is not None and not isinstance(config, PAConfig):
            raise ValueError('config must be PAConfig or VideoEntryConfig')
        vc = VideoEntryConfig(pa_config=PAConfig() if config is None else config) if video_config is None else video_config
        if not isinstance(vc, VideoEntryConfig):
            raise ValueError('video_config must be VideoEntryConfig')
        if config is not None:
            from dataclasses import replace
            vc = replace(vc, pa_config=config)
    c, tick, duration = _resolve(frame, vc)
    f = build_features(frame, c.pa_config.features)
    annotations = annotate_attempts(frame, context, c)
    eligible = annotations.signals.loc[annotations.signals.trade_eligible.astype(bool)].copy()
    valid = eligible.stop.notna() & eligible.target.notna() & (eligible.initial_risk > 0)
    submitted = eligible.loc[valid, SIGNAL_COLUMNS].copy()
    trades, executed, summary = execute(f, submitted, c.pa_config, close_at_end)
    for name in ('attempt_number', 'trade_eligible', 'available_close'):
        executed[name] = eligible.loc[executed.index, name]
    invalid = eligible.loc[~valid].copy()
    invalid['status'] = 'rejected'
    invalid['status_reason'] = 'VIDEO.STRUCTURE_OR_ATR_UNAVAILABLE'
    executed = pd.concat([executed, invalid]).sort_index()
    summary.update(source_version=VERSION, tick_size=tick,
        background_model='supplied_context' if context is not None else 'sticky_EMA_research',
        all_candidate_count=len(annotations.signals),
        attempt_trigger_count=int((annotations.events.event == 'attempt_trigger').sum()),
        timestamp_basis='bar_open; observations available at bar close',
        bar_duration=None if duration is None else str(duration))
    return PAResult(trades=trades, signals=executed.reset_index(drop=True),
                    states=annotations.states, features=f, summary=summary,
                    journal=annotations.events)
