"""Causal full-position management research, separate from the frozen engine.

Plan rows describe decisions at bar close and become executable at the next bar.
No entry-price breakeven rule and no per-candle trailing stop are implemented.
"""
from dataclasses import dataclass, field, replace
from math import isfinite
import pandas as pd
from .config import PAConfig
from .structural import annotate_structure


@dataclass(frozen=True)
class ManagementConfig:
    pa_config: PAConfig = field(default_factory=PAConfig)
    stop_buffer_atr: float = .10
    protection_break_atr: float = .10
    strong_body: float = .60
    strong_close: float = .75
    remote_target_r: float = 10.0
    mode: str = 'managed'

    def __post_init__(self):
        if not isinstance(self.pa_config, PAConfig):
            raise ValueError('pa_config must be PAConfig')
        for name in ('stop_buffer_atr', 'protection_break_atr', 'strong_body',
                     'strong_close', 'remote_target_r'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                raise ValueError(name + ' must be finite and nonnegative')
        if not 0 < self.strong_body < 1 or not .5 < self.strong_close < 1 or self.remote_target_r <= 0:
            raise ValueError('invalid strong-bar thresholds or remote target')
        if self.mode not in ('managed', 'fixed'):
            raise ValueError('mode must be managed or fixed')


PLAN_COLUMNS = ['bar', 'time', 'available_bar', 'effective_bar', 'phase', 'instructions'] + [
    prefix + name for prefix in ('long_', 'short_') for name in
    ('stop', 'stop_event_ids', 'target', 'target_event_ids', 'exit', 'reason', 'exit_event_ids')]


def _resolve(config):
    if config is None:
        return ManagementConfig()
    if isinstance(config, PAConfig):
        return ManagementConfig(pa_config=config)
    if not isinstance(config, ManagementConfig):
        raise ValueError('config must be ManagementConfig or PAConfig')
    return config


def _aligned(frame, annotation, name):
    if annotation is not None and (not isinstance(annotation, pd.DataFrame) or
            not annotation.index.equals(frame.index)):
        raise ValueError(name + ' must have exactly the frame index')


def _strong(row, side, config):
    width = row.high - row.low
    if width <= 0:
        return False
    location = (row.close - row.low) / width
    return (side * (row.close - row.open) > 0 and
            abs(row.close - row.open) / width >= config.strong_body and
            (location >= config.strong_close if side == 1 else location <= 1 - config.strong_close))


def build_management_plan(frame, context=None, structure=None, config=None):
    """Return one indexed row with both directional instructions per input bar.

    context columns are phase (or background), obstacle_long/obstacle_short and
    optional obstacle_event_ids. Obstacles are known at that row's close. A limit
    from this row may first fill on the next bar. Missing phase is transition.
    Structural events must retain their original confirmation/availability bars.
    Only pivot_protected events referencing earlier high/low confirmations can
    create stop candidates. Their confirming break must also pass this module's
    strong-bar research threshold, either now or on a later strong break.
    Stops monotonically tighten independently for each direction. An executor
    must also clamp them against the individual position's existing stop.
    """
    c = _resolve(config)
    if not isinstance(frame, pd.DataFrame) or not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError('frame requires DatetimeIndex')
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing or frame.index.hasnans:
        raise ValueError('frame index must be unique increasing and non-null')
    if not frame.columns.is_unique or any(n not in frame for n in ('open', 'high', 'low', 'close')):
        raise ValueError('unique OHLC columns required')
    for row in frame[['open', 'high', 'low', 'close']].itertuples(index=False):
        if not all(isfinite(float(v)) for v in row) or row.high < max(row.open, row.close, row.low) or row.low > min(row.open, row.close, row.high):
            raise ValueError('invalid finite OHLC')
    _aligned(frame, context, 'context')
    if structure is None:
        structure = annotate_structure(frame)
    _aligned(frame, structure, 'structure')
    known = {}; candidates = {1: [], -1: []}
    stops = {1: None, -1: None}; stop_ids = {1: (), -1: ()}
    rows = []
    for i, (time, row) in enumerate(frame.iterrows()):
        sr = structure.iloc[i]
        ctx = context.iloc[i] if context is not None else row
        phase = ctx.get('phase', ctx.get('background', 'transition'))
        if phase == 'narrow': phase = 'narrow_channel'
        if phase == 'broad': phase = 'broad_channel'
        events = sr.get('events', ())
        for event in events:
            if (type(event.get('available_bar')) is not int or type(event.get('confirmed_bar')) is not int
                    or event['available_bar'] != i or event['confirmed_bar'] != i):
                raise ValueError('structural event must appear only at its confirmation close')
            eid = event['event_id']
            if eid in known:
                raise ValueError('duplicate structural event_id')
            kind = event['kind']
            if kind == 'protected_structure_break' and event['side'] in (-1, 1):
                broken = -event['side']
                candidates[broken] = []
                stops[broken] = None
                stop_ids[broken] = ()
            if kind == 'pivot_confirmed' and (type(event.get('pivot_bar')) is not int or not 0 <= event['pivot_bar'] < i):
                raise ValueError('pivot must predate confirmation')
            if kind == 'pivot_protected':
                side = event['side']; refs = tuple(event.get('source_event_ids', ()))
                if side not in (-1, 1) or len(refs) != 2 or any(j not in known for j in refs):
                    raise ValueError('protection requires two previously confirmed pivots')
                prior, pivot = [known[j] for j in refs]
                if (prior['kind'] != 'pivot_confirmed' or pivot['kind'] != 'pivot_confirmed' or
                        prior['side'] != side or pivot['side'] != -side or
                        not prior['pivot_bar'] < pivot['pivot_bar'] < pivot['confirmed_bar'] < i or
                        prior['confirmed_bar'] >= pivot['confirmed_bar'] or
                        event['pivot_bar'] != pivot['pivot_bar'] or event['price'] != pivot['price']):
                    raise ValueError('invalid protection chronology or pivot identity')
                # Structure exposes one current protected pivot. Superseded
                # weak candidates cannot later acquire protection retroactively.
                candidates[side] = [(event, prior, pivot)]
            known[eid] = dict(event)
        if c.mode == 'managed':
            for side in (1, -1):
                for event, prior, pivot in candidates[side]:
                    atr = float(pivot['atr'])
                    if not isfinite(atr) or atr <= 0:
                        raise ValueError('protection ATR must be finite positive')
                    if side * (row.close - prior['price']) > c.protection_break_atr * atr and _strong(row, side, c):
                        proposed = pivot['price'] - side * c.stop_buffer_atr * atr
                        if side * (row.close - proposed) > 0 and (stops[side] is None or side * (proposed - stops[side]) > 0):
                            stops[side] = float(proposed)
                            stop_ids[side] = tuple(event.get('source_event_ids', ())) + (event['event_id'],)
                            if i > event['confirmed_bar']:
                                stop_ids[side] += ('MANAGEMENT.STRONG_PROTECTION.' + str(side) + '.' + str(i),)
        for side in (1, -1):
            reason = ''; ids = ()
            if c.mode == 'managed':
                for event in events:
                    if event['side'] == -side and event['kind'] in ('protected_structure_break', 'mtr_opposite_break', 'mtr_candidate_confirmed'):
                        if event['kind'] == 'protected_structure_break' or _strong(row, -side, c):
                            reason = 'protected_structure_break' if event['kind'] == 'protected_structure_break' else 'opposite_strong_break'
                            ids = tuple(event.get('source_event_ids', ())) + (event['event_id'],)
                            break
            target = None; target_ids = ()
            if c.mode == 'managed' and phase in ('range', 'broad_channel'):
                target = ctx.get('obstacle_long' if side == 1 else 'obstacle_short')
                evidence = ctx.get('evidence', {})
                bounds = evidence.get('range_bounds') if isinstance(evidence, dict) else None
                if (target is None or pd.isna(target)) and bounds is not None:
                    target = bounds[1] if side == 1 else bounds[0]
                pivot_obstacle = None
                if (target is None or pd.isna(target)) and isinstance(evidence, dict):
                    pivot_obstacle = evidence.get('last_slow_high' if side == 1 else 'last_slow_low')
                    if (isinstance(pivot_obstacle, dict) and pivot_obstacle.get('confirmed_bar', i+1) <= i
                            and side * (pivot_obstacle['price'] - row.close) > 0):
                        target = pivot_obstacle['price']
                    else:
                        pivot_obstacle = None
                if target is not None and not pd.isna(target):
                    target = float(target)
                    if not isfinite(target): raise ValueError('obstacle must be finite')
                    target_ids = tuple(ctx.get('obstacle_event_ids', ()))
                    if not target_ids and pivot_obstacle is not None and 'event_id' in pivot_obstacle:
                        target_ids = (pivot_obstacle['event_id'],)
                    if not target_ids:
                        target_ids = ('MANAGEMENT.OBSTACLE.' + str(side) + '.' + str(i),)
                else:
                    target = None
            rows.append(dict(bar=i, time=time, available_bar=i, effective_bar=i+1,
                side=side, phase=phase, stop=stops[side], stop_event_ids=stop_ids[side],
                target=target, target_event_ids=target_ids, exit_next=bool(reason),
                exit_reason=reason, exit_event_ids=ids))
    wide = []
    for i in range(len(frame)):
        first, second = rows[2*i:2*i+2]
        record = {name: first[name] for name in ('bar', 'time', 'available_bar', 'effective_bar', 'phase')}
        for prefix, instruction in (('long_', first), ('short_', second)):
            for name in ('stop', 'stop_event_ids', 'target', 'target_event_ids', 'exit_event_ids'):
                record[prefix + name] = instruction[name]
            record[prefix + 'exit'] = instruction['exit_next']
            record[prefix + 'reason'] = instruction['exit_reason']
        record['instructions'] = {}
        for instruction in (first, second):
            item = {name: instruction[name] for name in ('stop', 'target', 'exit_next', 'stop_event_ids', 'target_event_ids', 'exit_event_ids')}
            item['reason'] = instruction['exit_reason']
            item['decision_event_id'] = 'MANAGEMENT.DECISION.' + str(instruction['side']) + '.' + str(i)
            item['source_event_ids'] = tuple(dict.fromkeys(instruction['stop_event_ids'] + instruction['target_event_ids'] + instruction['exit_event_ids']))
            record['instructions'][instruction['side']] = item
        wide.append(record)
    result = pd.DataFrame(wide, columns=PLAN_COLUMNS, index=frame.index)
    for name in ('long_stop', 'short_stop', 'long_target', 'short_target'):
        result[name] = pd.to_numeric(result[name], errors='raise').astype(float)
    return result


def execute_managed(features, signals, config, context=None, structure=None, close_at_end=False):
    """Run the shared executor with causal management or a fixed remote target.

    Both modes use original planned stops and sizes with the same remote target.
    Legacy per-bar trailing/opposite-bar exits are disabled. Resting orders keep
    their planned units and cash-risk denominator even after adverse entry gaps.
    """
    from .execution import execute
    c = _resolve(config)
    execution = replace(c.pa_config.execution, fill_risk_policy='resting_stop',
                        trail_structure=False, exit_on_opposite_strong=False)
    base = replace(c.pa_config, execution=execution)
    prepared = signals.copy(deep=True)
    prepared['target'] = prepared['entry'] + prepared['side'] * (prepared['entry'] - prepared['stop']).abs() * c.remote_target_r
    plan = None if c.mode == 'fixed' else build_management_plan(features, context, structure, c)
    if plan is None:
        return execute(features, prepared, base, close_at_end=close_at_end)
    return execute(features, prepared, base, close_at_end=close_at_end, management_plan=plan)

