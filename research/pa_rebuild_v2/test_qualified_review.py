"""Offline review. Only prepare is mocked, all qualification/execution is real."""
import copy
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import numpy as np
import pandas as pd
from pa_engine.price_action.config import PAConfig, ExecutionConfig
from pa_engine.price_action.opportunity import OpportunityConfig, audit_opportunities
from pa_engine.price_action.qualified import run_qualified
from pa_engine.price_action.reconstructed import ReconstructedConfig, execute_reconstructed
from pa_engine.price_action.managed_execution import build_management_plan
from pa_engine.price_action.video_entries import AttemptAnnotations


def fixture(obstacle=14., gap=False):
    ix = pd.date_range('2025-01-01', periods=6, freq='h', tz='UTC')
    f = pd.DataFrame(dict(open=[10.,10.,13. if gap else 10.5,12.,14.,14.],
        high=[10.5,10.5,13.5 if gap else 12.,14.5,14.5,14.5],
        low=[9.5,9.5,12.5 if gap else 10.4,11.5,13.5,13.5],
        close=[10.,10.,13. if gap else 11.5,14.,14.,14.], spread=.1,
        ready=True, atr=1.), index=ix)
    ctx = pd.DataFrame(dict(phase='broad_channel', obstacle_long=obstacle,
        obstacle_short=6., evidence=[{'marker':[42]} for _ in ix],
        obstacle_event_ids=[(42,)]*6), index=ix)
    st = pd.DataFrame({'events':[()]*6}, index=ix)
    q = dict(signal_id=0,bar=1,time=ix[1],setup='review',side=1,
        entry=10.6,stop=9.,target=14.,expiry_bar=2,background='broad_channel',
        evidence={'nested':{'marker':[7]}},rule_ids=('REVIEW.FIXTURE',),
        status='pending',status_reason='',fill_bar=None,initial_risk=1.6,
        attempt_number=2,trade_eligible=True,available_close=ix[2])
    signals=pd.DataFrame([q,dict(q,signal_id=1,trade_eligible=False,attempt_number=1)])
    ann=AttemptAnnotations(pd.DataFrame([{'candidate_id':0,'event':'candidate','evidence':{'marker':[1]}}]),
        signals,pd.DataFrame({'marker':[1]}))
    c=ReconstructedConfig(pa_config=PAConfig(execution=ExecutionConfig(risk_cash=100.,daily_loss_fraction=1.)))
    return f,ann,ctx,st,c


def run(data):
    f,ann,ctx,st,c=data
    with patch('pa_engine.price_action.qualified.prepare_reconstructed', return_value=(f,ann,ctx,st)) as prepare:
        out=run_qualified(f,c,OpportunityConfig(average_bar_period=2))
    prepare.assert_called_once()
    return out


class QualifiedReview(unittest.TestCase):
    def test_nonempty_real_fill_and_candidate_journal_evidence(self):
        data=fixture(); out=run(data)
        self.assertEqual(len(out.trades),1)
        self.assertEqual(out.signals.signal_id.tolist(),[0,1])
        self.assertEqual(out.signals.iloc[0].status,'filled')
        self.assertEqual(out.signals.iloc[1].status_reason,'RECONSTRUCTED.NOT_SECOND_ATTEMPT')
        self.assertNotIn('opportunity_audit',out.signals.iloc[1].evidence)
        self.assertIn('pending_space_check',out.signals.iloc[0].evidence)
        a=out.trades.iloc[0].evidence['opportunity_audit']
        self.assertTrue(a['eligible']); self.assertEqual(a['source_event_ids'],(42,))
        self.assertEqual((a['available_bar'],a['first_active_bar']),(1,2))
        self.assertEqual(out.trades.iloc[0].entry_bar,2)
        pd.testing.assert_frame_equal(out.journal,data[1].events)
        self.assertEqual(out.summary['submitted_candidate_count'],1)
        self.assertFalse(out.summary['profitability_verified'])

    def test_rejected_real_pipeline_retains_all_candidates(self):
        out=run(fixture(obstacle=11.))
        self.assertTrue(out.trades.empty)
        q=out.signals.iloc[0]
        self.assertEqual(q.status_reason,'OPPORTUNITY.INSUFFICIENT_NET_REWARD_RISK')
        self.assertFalse(q.trade_eligible)
        self.assertFalse(q.evidence['opportunity_audit']['eligible'])
        self.assertEqual(len(out.signals),2); self.assertEqual(len(out.journal),1)
        self.assertEqual(out.summary['opportunity_rejections'],1)

    def test_gap_beyond_planned_risk_remains_real_fill(self):
        out=run(fixture(gap=True)); t=out.trades.iloc[0]
        self.assertEqual(out.signals.iloc[0].status,'filled')
        self.assertAlmostEqual(t.entry_price,13.1)
        self.assertGreater(t.entry_price-t.stop,t.initial_risk)
        self.assertAlmostEqual(t.initial_risk,1.7)
        self.assertNotIn('EX.FILL_RISK_OR_TARGET',out.signals.status_reason.tolist())
        base=run(fixture()).trades.iloc[0]
        self.assertEqual(t.units,base.units)

    def test_unknown_policy_is_explicit_and_rejects(self):
        out=run(fixture(obstacle=None))
        self.assertEqual(out.signals.iloc[0].status_reason,'OPPORTUNITY.KNOWN_OBSTACLE_UNAVAILABLE')
        self.assertEqual(out.summary['unknown_space_policy'],'reject_before_submission')
        self.assertTrue(out.trades.empty)

    def test_failed_premise_at_signal_close(self):
        data=fixture(); data[3].at[data[0].index[1],'events']=({'event_id':99,
            'available_bar':1,'confirmed_bar':1,'kind':'protected_structure_break','side':-1},)
        out=run(data)
        self.assertEqual(out.signals.iloc[0].status_reason,'OPPORTUNITY.PREMISE_ALREADY_FAILED')
        self.assertTrue(out.trades.empty)

    def test_remote_and_obstacle_nearest_both_sides_and_cost_symmetry(self):
        f,ann,ctx,st,c=fixture(); ex=ExecutionConfig(slippage=.02,commission_per_unit=.01)
        q=ann.signals.iloc[:1].copy(); q['target']=12.
        p=build_management_plan(f,ctx,st)
        a=audit_opportunities(f,q,p,ex,OpportunityConfig(average_bar_period=2)).iloc[0]
        self.assertEqual(a.effective_target,12.)
        self.assertAlmostEqual(a.planned_unit_risk,1.76)
        self.assertAlmostEqual(a.planned_unit_reward,1.24)
        m=f.copy(); m['open']=-f.open; m['close']=-f.close; m['high']=-f.low; m['low']=-f.high
        z=q.copy(); z['side']=-1
        for k in ('entry','stop','target'): z[k]=-q[k]
        ctx=ctx.copy(); ctx['obstacle_short']=-14.
        b=audit_opportunities(m,z,build_management_plan(m,ctx,st),ex,OpportunityConfig(average_bar_period=2)).iloc[0]
        self.assertEqual(b.effective_target,-12.)
        self.assertAlmostEqual(a.planned_unit_risk,b.planned_unit_risk)
        self.assertAlmostEqual(a.planned_unit_reward,b.planned_unit_reward)

    def test_nonempty_prefix_and_changed_future_keep_closed_past(self):
        data=fixture(); full=run(data)
        shorter=copy.deepcopy(data)
        for i in (0,2,3): shorter=list(shorter); shorter[i]=shorter[i].iloc[:4].copy()
        prefix=run(shorter)
        self.assertEqual(len(prefix.trades),1)
        pd.testing.assert_frame_equal(prefix.trades,full.trades)
        altered=copy.deepcopy(data); altered[0].iloc[4:,:4]*=3
        other=run(altered)
        pd.testing.assert_frame_equal(full.trades,other.trades)
        pd.testing.assert_frame_equal(full.signals,other.signals)

    def test_does_not_mutate_inputs_or_change_unqualified_execution(self):
        data=fixture(); before=copy.deepcopy(data); baseline=execute_reconstructed(data[0],data[1],data[4],data[2],data[3])
        run(data)
        for i in (0,2,3): pd.testing.assert_frame_equal(data[i],before[i])
        pd.testing.assert_frame_equal(data[1].signals,before[1].signals)
        pd.testing.assert_frame_equal(data[1].events,before[1].events)
        again=execute_reconstructed(data[0],data[1],data[4],data[2],data[3])
        pd.testing.assert_frame_equal(baseline.trades,again.trades)
        pd.testing.assert_frame_equal(baseline.signals,again.signals)

    def test_nonfinite_and_config_scalar_bool_validation(self):
        for bad in (True,np.bool_(True),float('inf'),float('-inf'),float('nan')):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError): OpportunityConfig(min_net_reward_risk=bad)
        f,ann,ctx,st,c=fixture(); p=build_management_plan(f,ctx,st)
        for column in ('entry','stop','target','bar','side'):
            for bad in (float('inf'),float('-inf')):
                q=ann.signals.iloc[:1].copy(); q[column]=bad
                with self.subTest(column=column,bad=bad):
                    with self.assertRaises((ValueError,OverflowError)):
                        audit_opportunities(f,q,p,c.pa_config.execution,OpportunityConfig(average_bar_period=2))
        for column in ('bar','side'):
            q=ann.signals.iloc[:1].copy(); q[column]=True
            with self.assertRaises(ValueError): audit_opportunities(f,q,p,c.pa_config.execution)

    def test_review_bug_bool_price_must_be_rejected(self):
        f,ann,ctx,st,c=fixture()
        for column in ('entry','stop','target'):
            for bad in (True,np.bool_(True)):
                q=ann.signals.iloc[:1].copy(); q[column]=bad
                with self.subTest(column=column,bad=bad):
                    with self.assertRaises(ValueError):
                        audit_opportunities(f,q,build_management_plan(f,ctx,st),c.pa_config.execution,OpportunityConfig(average_bar_period=2))

    def test_review_bug_returned_nested_evidence_independent_of_input(self):
        data=fixture(); out=run(data)
        data[1].signals.iloc[0].evidence['nested']['marker'].append(8)
        self.assertEqual(out.signals.iloc[0].evidence['nested']['marker'],[7])


if __name__=='__main__': unittest.main(verbosity=2)