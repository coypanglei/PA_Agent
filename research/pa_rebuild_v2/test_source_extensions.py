"""Standalone extension tests, run directly with bundled Python -B."""
import pathlib
import sys
import unittest
from dataclasses import replace
sys.dont_write_bytecode=True
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from test_price_action import pa, bars, simulate, config, signals, canonical
import pandas as pd
from review_price_action.structural import StructuralConfig, annotate_structure
from review_price_action.video_entries import VideoEntryConfig, annotate_attempts, run_video_entries


def path_frame(values):
    rows=[]
    for i,c in enumerate(values):
        o=values[max(0,i-1)]
        rows.append((o,max(o,c)+.05,min(o,c)-.05,c))
    return bars(rows)


def events(out,kind=None):
    return [e for row in out.events for e in row if kind is None or e['kind']==kind]


def structure_fixture():
    # Explicit successive highs/lows, then old protection break and extreme retest.
    return path_frame([10,10,11,12,12,11,10,10,11,12,13,14,14,13,12,12,13,14,15,15,14,13,11,10,11,13,14.8,14.8,13,11,10,9,8])


def scfg(**kw):
    return replace(StructuralConfig(atr_period=2,reversal_atr=.5,min_pivot_bars=1,break_atr=.05,test_tolerance_atr=.3,strong_body=.5,strong_close=.7),**kw)


def attempt_fixture():
    # First pullback, bearish candle crossing prior high, continued same attempt,
    # pause, second candidate, no fill, replacement candidate, next-bar fill.
    return bars([(109,110,108,109),(109,109,107,108),(108.8,109.3,107.5,108),
                 (108,109.5,107.5,108.5),(108.5,109.2,107.5,108),
                 (108,109.15,107.5,108),(108,109.4,107.5,108.5)])


def vcfg(**kw):
    p=pa.PAConfig(features=pa.FeatureConfig(atr_period=2,ema_period=2,range_lookback=2,efficiency_period=2,overlap_period=2),execution=pa.ExecutionConfig(risk_cash=100))
    return VideoEntryConfig(tick_size=.1,bar_duration='1h',pa_config=p,**kw)


def context(f,side=1):
    return pd.DataFrame(dict(direction=side,structure_anchor=105. if side==1 else -105.),index=f.index)


class StructuralTests(unittest.TestCase):
    def test_all_prefixes_suffix_and_nonempty_events(self):
        f=structure_fixture();a=annotate_structure(f,scfg())
        self.assertGreater(len(events(a,'pivot_confirmed')),3)
        self.assertTrue(events(a,'mtr_candidate_confirmed'))
        for n in range(1,len(f)+1):
            pd.testing.assert_frame_equal(annotate_structure(f.iloc[:n],scfg()),a.iloc[:n])
            if n<len(f):
                b=f.copy();b.iloc[n:]=b.iloc[n:]*4
                pd.testing.assert_frame_equal(annotate_structure(b,scfg()).iloc[:n],a.iloc[:n])

    def test_pivots_protection_and_reference_availability(self):
        out=annotate_structure(structure_fixture(),scfg());ee=events(out)
        ids={e['event_id']:e for e in ee}
        pivots=events(out,'pivot_confirmed')
        for a,b in zip(pivots,pivots[1:]):self.assertEqual(a['side'],-b['side'])
        for i,row in out.iterrows():
            for e in row.events:
                self.assertEqual(e['available_bar'],row.bar)
                self.assertEqual(e['confirmed_bar'],row.bar)
                for ref in e.get('source_event_ids',()):self.assertLessEqual(ids[ref]['confirmed_bar'],row.bar)
        for e in pivots:
            self.assertAlmostEqual(e['atr'],out.iloc[e['pivot_bar']].atr)
            self.assertLess(e['pivot_bar'],e['confirmed_bar'])
            self.assertNotIn(e['event_id'],[x['event_id'] for x in out.iloc[e['pivot_bar']].events])
        protected=events(out,'pivot_protected');self.assertTrue(protected)
        for e in protected:
            for ref in e['source_event_ids']:self.assertLess(ids[ref]['confirmed_bar'],e['confirmed_bar'])
        for e in events(out,'protected_structure_break'):
            self.assertLess(ids[e['source_event_ids'][0]]['confirmed_bar'],e['confirmed_bar'])

    def test_mtr_requires_separate_later_stages_and_observation_only(self):
        out=annotate_structure(structure_fixture(),scfg())
        self.assertNotIn('signals',out.columns)
        self.assertNotIn('trades',out.columns)
        for e in events(out,'mtr_candidate_confirmed'):
            self.assertLess(e['break_bar'],e['test_bar'])
            self.assertLess(e['test_bar'],e['opposite_bar'])
            self.assertLess(e['opposite_bar'],e['confirmed_bar'])
        self.assertFalse(events(annotate_structure(structure_fixture(),scfg(mtr_expiry_bars=1)),'mtr_candidate_confirmed'))
        invalid=path_frame(list(structure_fixture().close.iloc[:23])+[17,18,19])
        self.assertTrue(events(annotate_structure(invalid,scfg()),'mtr_invalidated'))

    def test_mirror_flat_monotonic_and_configuration(self):
        f=structure_fixture();m=f.copy()
        m['open']=-f.open;m['close']=-f.close;m['high']=-f.low;m['low']=-f.high
        self.assertEqual(events(annotate_structure(m,scfg()),'mtr_candidate_confirmed')[0]['side'],1)
        for x in ([10]*20,list(range(10,35))):self.assertFalse(events(annotate_structure(path_frame(x),scfg()),'pivot_confirmed'))
        for kw in (dict(reversal_atr='1'),dict(min_pivot_bars=True),dict(strong_close=.4)):
            with self.assertRaises(ValueError):scfg(**kw)

    def test_gap_partial_complete_expiry_snapshot(self):
        f=bars([(9,10,8,9),(10,11,9,10),(12.5,13,12,12.5),(12,13,11,12),(11,12,9,10)])
        out=annotate_structure(f,scfg())
        created=[e for e in out.iloc[2].events if e['kind']=='microgap_created'][0]
        self.assertEqual((created['lower'],created['upper']),(10.,12.))
        self.assertEqual(out.iloc[2].active_gaps[0]['remaining'],2.)
        self.assertIn('gap_partially_filled',[e['kind'] for e in out.iloc[3].events])
        self.assertIn('gap_filled',[e['kind'] for e in out.iloc[4].events])
        unchanged=f.copy();unchanged.iloc[3:]=[(12.5,13,12,12.5)]*2
        self.assertTrue(events(annotate_structure(unchanged,scfg(gap_lifetime_bars=1)),'gap_expired'))


class EntryTests(unittest.TestCase):
    def test_bearish_cross_and_continuation_is_one_attempt(self):
        f=attempt_fixture();out=annotate_attempts(f,context(f),vcfg())
        t=out.events[out.events.event=='attempt_trigger']
        self.assertEqual(list(t.bar),[2,6])
        self.assertEqual(list(t.attempt_number),[1,2])
        self.assertLess(f.iloc[2].close,f.iloc[2].open)
        self.assertFalse(((out.events.bar==3)&(out.events.event=='attempt_trigger')).any())
        self.assertEqual(list(out.signals.bar),[1,4,5])
        self.assertEqual(list(out.signals.attempt_number),[1,2,2])

    def test_candidates_exist_before_trigger_no_backfill_all_prefixes(self):
        f=attempt_fixture();full=annotate_attempts(f,context(f),vcfg())
        for n in range(1,len(f)+1):
            a=annotate_attempts(f.iloc[:n],context(f.iloc[:n]),vcfg())
            for name in ('events','signals','states'):
                b=getattr(full,name);b=b[b.bar<n].reset_index(drop=True)
                pd.testing.assert_frame_equal(canonical(getattr(a,name).reset_index(drop=True)),canonical(b),check_dtype=False)
        # Final-row candidate must exist even when no following bar exists yet.
        end=annotate_attempts(f.iloc[:6],context(f.iloc[:6]),vcfg())
        self.assertEqual(end.signals.iloc[-1].bar,5)
        altered=f.copy();altered.iloc[6]=[108,109.15,107.5,108]
        b=annotate_attempts(altered,context(altered),vcfg())
        pd.testing.assert_frame_equal(full.signals[full.signals.bar<6].reset_index(drop=True),b.signals[b.signals.bar<6].reset_index(drop=True))

    def test_tick_metadata_close_time_and_actual_next_bar_fill(self):
        f=attempt_fixture();out=annotate_attempts(f,context(f),vcfg())
        q=out.signals[out.signals.bar==5].iloc[0]
        self.assertAlmostEqual(q.entry,f.iloc[5].high+.1)
        self.assertEqual(q.expiry_bar,6)
        self.assertEqual(q.available_close,f.index[5]+pd.Timedelta('1h'))
        run=run_video_entries(f,vcfg(),context=context(f))
        self.assertEqual(run.signals.iloc[0].status,'cancelled')
        self.assertEqual(run.signals.iloc[0].status_reason,'EX.PREMISE_BREAK_LEVEL_FAILED')
        self.assertEqual(run.signals.iloc[1].status,'filled')
        self.assertEqual(run.signals.iloc[1].fill_bar,6)
        self.assertEqual(run.summary['open_position']['entry_bar'],6)
        self.assertTrue(run_video_entries(f.iloc[:6],vcfg(),context=context(f.iloc[:6])).summary['pending_order'] is not None)
        with self.assertRaises(ValueError):annotate_attempts(f,context(f),VideoEntryConfig())

    def test_execution_prefix_and_close_reset_does_not_cancel_prior_intrabar_event(self):
        f=attempt_fixture();c=context(f)
        full=run_video_entries(f,vcfg(),context=c)
        for n in range(2,len(f)+1):
            a=run_video_entries(f.iloc[:n],vcfg(),context=c.iloc[:n])
            pd.testing.assert_frame_equal(a.journal,full.journal[full.journal.bar<n].reset_index(drop=True),check_dtype=False)
            aa=a.signals.drop(columns=['status','status_reason','fill_bar'])
            bb=full.signals[full.signals.bar<n].drop(columns=['status','status_reason','fill_bar']).reset_index(drop=True)
            pd.testing.assert_frame_equal(canonical(aa),canonical(bb),check_dtype=False)
        c.loc[c.index[6],'direction']=-1
        out=annotate_attempts(f,c,vcfg())
        e=out.events[out.events.bar==6]
        self.assertIn('candidate_trigger',list(e.event))
        self.assertIn('reset',list(e.event))
        self.assertNotIn('candidate',list(e.event))

    def test_short_mirror_and_bullish_down_cross(self):
        f=attempt_fixture();m=f.copy()
        m['open']=-f.open;m['close']=-f.close;m['high']=-f.low;m['low']=-f.high
        out=annotate_attempts(m,context(m,-1),vcfg())
        t=out.events[out.events.event=='attempt_trigger']
        self.assertEqual(list(t.bar),[2,6]);self.assertTrue((t.side==-1).all())
        self.assertGreater(m.iloc[2].close,m.iloc[2].open)

    def test_equal_high_pauses_and_candidate_is_prospective(self):
        f=attempt_fixture().iloc[:5].copy()
        f.loc[f.index[4],'high']=f.iloc[3].high
        out=annotate_attempts(f,context(f),vcfg())
        self.assertIn('pause',list(out.events[out.events.bar==4].event))
        q=out.signals[out.signals.bar==4].iloc[0]
        self.assertEqual(q.attempt_number,2)
        self.assertEqual(q.expiry_bar,5)
        self.assertFalse(((out.events.event=='candidate_trigger')&(out.events.candidate_id==q.signal_id)).any())

    def test_invalid_duration_and_boolean_direction_rejected(self):
        f=attempt_fixture()
        with self.assertRaises(ValueError):replace(vcfg(),bar_duration='NaT')
        c=context(f);c['direction']=True
        with self.assertRaises(ValueError):annotate_attempts(f,c,vcfg())

    def test_unknown_close_time_is_not_inferred(self):
        f=attempt_fixture();c=replace(vcfg(),bar_duration=None)
        out=annotate_attempts(f,context(f),c)
        self.assertTrue(out.signals.available_close.isna().all())
        self.assertFalse(out.signals.iloc[0].evidence['close_time_known'])
        with self.assertRaises(ValueError):VideoEntryConfig(tick_size=.1,order_lifetime_bars=2)
        bad=context(f);bad.index=bad.index+pd.Timedelta('1min')
        with self.assertRaises(ValueError):annotate_attempts(f,bad,c)

    def test_attempt_trigger_need_not_reach_full_tick_candidate(self):
        f=attempt_fixture().iloc[:3].copy();f.loc[f.index[2],'high']=109.05
        out=annotate_attempts(f,context(f),vcfg())
        trigger=out.events[out.events.event=='attempt_trigger'].iloc[0]
        self.assertFalse(trigger.evidence['order_level_reached'])
        self.assertIn('candidate_expired',list(out.events.event))


class ExpiryReplacementTests(unittest.TestCase):
    def test_expiry_close_frees_consecutive_candidate_and_keeps_last_eligible(self):
        rows=[(100,100.5,99.5,100)]*3+[(100,101.5,99.5,101)]
        specs=[dict(bar=i,expiry_bar=i+1) for i in range(3)]
        tr,ss,sm=simulate(rows,specs)
        self.assertEqual(list(ss.status),['expired','expired','filled'])
        self.assertEqual(ss.iloc[2].fill_bar,3)
        _,ss,sm=simulate(rows[:3],specs)
        self.assertEqual(list(ss.status),['expired','expired','pending'])
        self.assertEqual(sm['pending_order']['signal_id'],2)


if __name__=='__main__':unittest.main(verbosity=2)
