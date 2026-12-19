"""Run directly with unittest. Does not load pytest/conftest or trade."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pa_engine.price_action.context import ContextConfig, build_context
from pa_engine.price_action.structural import StructuralConfig, annotate_structure


def frame(prices):
    close = np.asarray(prices, dtype=float)
    op = np.r_[close[0], close[:-1]] if len(close) else close.copy()
    return pd.DataFrame(dict(open=op, high=np.maximum(op, close)+.15,
        low=np.minimum(op, close)-.15, close=close),
        index=pd.date_range('2024-01-01', periods=len(close), freq='min', tz='UTC'))


def waves():
    prices = [100.]*8
    for target, count in [(115, 15), (107, 9), (124, 18), (120, 5),
                          (132, 13), (117, 16), (126, 10), (110, 17),
                          (118, 10), (98, 22), (106, 10), (90, 18)]:
        prices.extend(np.linspace(prices[-1], target, count+1)[1:])
    return frame(prices)


def config():
    return ContextConfig(fast=StructuralConfig(atr_period=3, reversal_atr=.8, min_pivot_bars=1),
        slow=StructuralConfig(atr_period=3, reversal_atr=2., min_pivot_bars=2))


def snapshots(f, events=None, protected=None):
    events = {} if events is None else events
    protected = {} if protected is None else protected
    rows = []
    p = None
    for i in range(len(f)):
        if i in protected:
            p = protected[i]
        rows.append(dict(atr=1., trend=0 if p is None else p['side'],
            protected=p, active_gaps=(), events=tuple(events.get(i, ()))))
    return pd.DataFrame(rows, index=f.index)


def pivot(side, price, bar):
    return dict(kind='pivot_confirmed', side=side, price=price,
                pivot_bar=bar-1, confirmed_bar=bar, event_id=bar+1)


def protection(side, price, bar):
    return dict(side=side, price=price, pivot_bar=bar-2,
                effective_bar=bar, event_id=bar+100)


class MultiscaleContextTests(unittest.TestCase):
    def test_real_structure_events_and_background_switch(self):
        f = waves()
        result = build_context(f, config())
        events = [e for row in result.evidence for e in row['slow_events']]
        self.assertTrue(any(e['kind'] == 'pivot_protected' for e in events))
        self.assertTrue(any(e['kind'] == 'protected_structure_break' for e in events))
        self.assertTrue((result.direction == 1).any())
        self.assertTrue((result.direction == -1).any())
        self.assertEqual(set(result.background), {'breakout', 'narrow_channel', 'broad_channel', 'range', 'transition'})
        self.assertTrue(any(row['retained_microgaps'] for row in result.evidence))
        self.assertTrue(any(row['pullback_bars'] > 0 for row in result.evidence))
        for row in result.evidence:
            for event in row['slow_events'] + row['fast_events']:
                self.assertLessEqual(event['available_bar'], row['available_bar'])
        self.assertTrue(np.isfinite(result.structure_anchor).all())
        self.assertTrue(result.index.equals(f.index))
        for row in result.itertuples():
            if row.background in ('range', 'transition'):
                self.assertEqual(row.direction, 0)
            elif row.direction:
                self.assertEqual(row.direction, row.evidence['slow_protection']['side'])
                self.assertEqual(row.structure_anchor, row.evidence['slow_protection']['price'])

    def test_every_prefix_and_changed_suffix(self):
        f = waves()
        complete = build_context(f, config())
        for n in range(len(f)+1):
            pd.testing.assert_frame_equal(build_context(f.iloc[:n], config()), complete.iloc[:n])
        n = len(f)//2
        changed = f.copy()
        changed.iloc[n:] = changed.iloc[n:]+77
        pd.testing.assert_frame_equal(build_context(changed, config()).iloc[:n], complete.iloc[:n])

    def test_price_mirror(self):
        f = waves()
        mirrored = f.copy()
        for name in ('open', 'close'):
            mirrored[name] = 300-f[name]
        mirrored['high'] = 300-f.low
        mirrored['low'] = 300-f.high
        a, b = build_context(f, config()), build_context(mirrored, config())
        np.testing.assert_array_equal(a.direction, -b.direction)
        np.testing.assert_allclose(a.structure_anchor, 300-b.structure_anchor)
        self.assertEqual(a.background.tolist(), b.background.tolist())
        for x, y in zip(a.evidence, b.evidence):
            self.assertAlmostEqual(x['pullback_depth_fraction'], y['pullback_depth_fraction'])
            self.assertEqual(x['pullback_bars'], y['pullback_bars'])

    def test_two_structural_passes(self):
        f = waves()
        with patch('pa_engine.price_action.context.annotate_structure', wraps=annotate_structure) as call:
            build_context(f, config())
        self.assertEqual(call.call_count, 2)
        self.assertEqual([len(x.args[0]) for x in call.call_args_list], [len(f), len(f)])

    def test_frozen_large_range_local_break_and_late_protection(self):
        # This controlled adapter fixture isolates hierarchy from DC detection.
        # 112 breaks local 110 but stays below the known major high 120.
        f = frame([100, 110, 105, 108, 106, 112, 111, 113, 121, 122, 123])
        p = protection(1, 95., 5)
        slow = snapshots(f, {1:[pivot(1, 120., 1)], 3:[pivot(-1, 90., 3)],
            5:[dict(kind='pivot_protected')],
            6:[pivot(1, 110., 6)],
            7:[pivot(-1, 99., 7), dict(kind='protected_structure_break')],
            8:[dict(kind='pivot_protected')]}, {5:p, 7:None, 8:p})
        fast = snapshots(f, {2:[dict(kind='leg_confirmed', side=1)],
            4:[dict(kind='leg_confirmed', side=-1)]})
        with patch('pa_engine.price_action.context.annotate_structure', side_effect=[fast, slow]):
            result = build_context(f)
        self.assertTrue((result.direction.iloc[:9] == 0).all())
        for evidence in result.evidence.iloc[3:9]:
            self.assertEqual(evidence['range_bounds'], (90., 120.))
            self.assertEqual(evidence['range_bounds_known_bar'], 3)
        self.assertEqual(result.direction.iloc[9], 1)
        self.assertIsNone(result.evidence.iloc[9]['range_bounds'])
        self.assertEqual(result.structure_anchor.iloc[5], 95.)
        self.assertEqual(result.evidence.iloc[4]['anchor_source'], 'research_first_close_fallback')
        self.assertNotEqual(result.structure_anchor.iloc[3], 95.)

    def test_local_opposition_slow_break_and_new_direction(self):
        f = frame([100, 105, 110, 109, 107, 108, 95, 94, 90, 89])
        up, down = protection(1, 98., 1), protection(-1, 111., 8)
        slow = snapshots(f, {1:[dict(kind='pivot_protected')],
            6:[dict(kind='protected_structure_break')],
            8:[dict(kind='pivot_protected')]}, {1:up, 6:None, 8:down})
        fast = snapshots(f, {4:[dict(kind='leg_confirmed', side=-1)],
                             5:[dict(kind='protected_structure_break', side=-1)]})
        with patch('pa_engine.price_action.context.annotate_structure', side_effect=[fast, slow]):
            result = build_context(f)
        self.assertEqual(result.direction.iloc[4], 1)
        self.assertEqual(result.direction.iloc[5], 1)
        self.assertEqual(result.direction.iloc[6], 0)
        self.assertEqual(result.background.iloc[6], 'transition')
        self.assertEqual(result.direction.iloc[8], 0)
        self.assertEqual(result.direction.iloc[9], -1)
        self.assertGreater(result.evidence.iloc[4]['pullback_depth_fraction'], 0)
        self.assertGreater(result.evidence.iloc[4]['opposite_fast_legs'], 0)

    def test_empty_and_validation(self):
        empty = frame([])
        result = build_context(empty)
        self.assertEqual(list(result.columns), ['direction', 'background', 'structure_anchor', 'evidence'])
        self.assertTrue(result.empty)
        self.assertTrue(result.index.equals(empty.index))
        with self.assertRaises(ValueError):
            build_context(waves(), object())
        with self.assertRaises(ValueError):
            ContextConfig(acceptance_bars=True)
        with self.assertRaises(ValueError):
            ContextConfig(slow=StructuralConfig(reversal_atr=.2))
        with self.assertRaises(ValueError):
            build_context(waves().reset_index(drop=True))


if __name__ == '__main__':
    unittest.main()
