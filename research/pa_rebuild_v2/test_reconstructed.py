"""Synthetic causal invariance and integration tests, never live data."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent / '_pydeps')]
import numpy as np
import pandas as pd
from pa_engine.price_action.config import PAConfig
from pa_engine.price_action.features import build_features
from pa_engine.price_action.reconstructed import (ReconstructedConfig, prepare_reconstructed,
    run_reconstructed, execute_reconstructed)
from pa_engine.price_action.video_entries import VideoEntryConfig, AttemptAnnotations
from pa_engine.price_action.types import SIGNAL_COLUMNS
from pa_engine.price_action.structural import annotate_structure


def sample(n=1500):
    rng = np.random.default_rng(38)
    change = rng.normal(.025, .6, n)
    close = 100 + np.cumsum(change)
    op = np.r_[close[0], close[:-1]]
    frame = pd.DataFrame(dict(open=op, high=np.maximum(op, close)+.2,
        low=np.minimum(op, close)-.2, close=close, spread=.02),
        index=pd.date_range('2020-01-01', periods=n, freq='15min', tz='UTC'))
    return frame


def config(**kwargs):
    return ReconstructedConfig(entry_config=VideoEntryConfig(tick_size=.01, bar_duration='15min'), **kwargs)


class ReconstructedTests(unittest.TestCase):
    def test_nonempty_prefix_and_future_suffix(self):
        frame = sample()
        c = config()
        _, whole, context, _ = prepare_reconstructed(frame, c)
        self.assertGreater(len(whole.signals), 0, 'must exercise actual candidates')
        self.assertTrue(whole.signals.trade_eligible.any(), 'must exercise H2')
        cut = 1100
        _, prefix, pctx, _ = prepare_reconstructed(frame.iloc[:cut], c)
        self.assertGreater(len(prefix.signals), 0)
        pd.testing.assert_frame_equal(prefix.signals.reset_index(drop=True),
            whole.signals.loc[whole.signals.bar < cut].reset_index(drop=True))
        pd.testing.assert_frame_equal(pctx, context.iloc[:cut])
        altered = frame.copy()
        altered.iloc[cut:, :4] += 1000
        _, future, fctx, _ = prepare_reconstructed(altered, c)
        pd.testing.assert_frame_equal(prefix.signals.reset_index(drop=True),
            future.signals.loc[future.signals.bar < cut].reset_index(drop=True))
        pd.testing.assert_frame_equal(pctx, fctx.iloc[:cut])

    def test_slow_events_are_exact_and_only_two_passes(self):
        frame = sample(400)
        c = config()
        _, _, context, structure = prepare_reconstructed(frame, c)
        slow = annotate_structure(frame, c.context_config.slow)
        self.assertEqual(list(structure.events), list(slow.events))
        self.assertEqual(list(structure.events), [e['slow_events'] for e in context.evidence])

    def test_all_candidates_preserved(self):
        frame = sample()
        c = config(managed=False, close_at_end=True)
        _, ann, _, _ = prepare_reconstructed(frame, c)
        result = run_reconstructed(frame, c)
        self.assertEqual(len(ann.signals), len(result.signals))
        self.assertTrue((result.signals.loc[~result.signals.trade_eligible.astype(bool),
            'status_reason'] == 'RECONSTRUCTED.NOT_SECOND_ATTEMPT').all())
        self.assertGreater(len(result.trades), 0)
        self.assertTrue(result.trades.setup.eq('video_second_entry').all())

    def test_handcrafted_nonempty_execution_prefix(self):
        frame = sample(100)
        # A pre-existing instruction is deliberately nonempty and reachable.
        i = 40
        side = 1
        entry = float(frame.iloc[i+1].open)
        signal = dict(signal_id=0, bar=i, time=frame.index[i], setup='video_second_entry',
            side=side, entry=entry, stop=entry-5, target=entry+50, expiry_bar=i+1,
            background='breakout', evidence={}, rule_ids=('TEST.MANUAL',), status='pending',
            status_reason='', fill_bar=None, initial_risk=5., attempt_number=2,
            trade_eligible=True, available_close=frame.index[i]+pd.Timedelta('15min'))
        ann = AttemptAnnotations(pd.DataFrame(), pd.DataFrame([signal]), pd.DataFrame())
        c = config(managed=False)
        a = execute_reconstructed(build_features(frame.iloc[:70], c.pa_config.features), ann, c)
        b = execute_reconstructed(build_features(frame, c.pa_config.features), ann, c)
        self.assertGreater(len(a.signals), 0)
        self.assertEqual(a.signals.iloc[0].status, b.signals.iloc[0].status)
        self.assertEqual(a.signals.iloc[0].fill_bar, b.signals.iloc[0].fill_bar)
        self.assertTrue(a.signals.iloc[0].status in ('filled', 'closed'))

    def test_flat_zero_has_explicit_reason(self):
        f = sample(100)
        f.loc[:, ['open','high','low','close']] = 100.
        r = run_reconstructed(f, config())
        self.assertEqual(len(r.trades), 0)
        self.assertEqual(r.summary['no_trade_reason'], 'NO_VALID_SECOND_ATTEMPT')

    def test_single_pa_source_and_fixed_remote(self):
        c = config(managed=False)
        with patch('pa_engine.price_action.reconstructed.execute_managed') as execute:
            execute.return_value = (pd.DataFrame(), pd.DataFrame(columns=SIGNAL_COLUMNS), {})
            f, ann, ctx, st = prepare_reconstructed(sample(100), c)
            execute_reconstructed(f, ann, c, ctx, st)
            self.assertIs(execute.call_args.args[2].pa_config, c.pa_config)
            self.assertEqual(execute.call_args.args[2].remote_target_r, 10.)
            self.assertEqual(execute.call_args.args[2].mode, 'fixed')


if __name__ == '__main__':
    unittest.main()
