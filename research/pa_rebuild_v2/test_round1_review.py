import copy
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pandas as pd
from test_management_hook import fixture, plan
from test_price_action import signals, config
from review_price_action.execution import execute

class Round1Review(unittest.TestCase):
    def test_none_plan_snapshot_complete_open_position(self):
        namespace={'__name__':'review_price_action.old_execution','__package__':'review_price_action'}
        snapshot=Path(__file__).with_name('execution_before_management.py.snapshot')
        exec(compile(snapshot.read_text(encoding='utf-8'),str(snapshot),'exec'),namespace)
        f=fixture().iloc[:2]; q=signals(f)
        old=namespace['execute'](f,q,config()); new=execute(f,q,config(),management_plan=None)
        pd.testing.assert_frame_equal(old[0],new[0]); pd.testing.assert_frame_equal(old[1],new[1])
        self.assertIsNotNone(new[2]['open_position'])
        a=copy.deepcopy(new[2]); a['open_position'].pop('initial_target',None)
        self.assertEqual(old[2],a)

    def test_target_restores_remote_after_small_target(self):
        f=fixture(); p=plan(f,{1:{1:{'target':102.5}},2:{1:{'target':None}}})
        f.loc[f.index[2],['high','low','close']]=[102.,100.,101.5]
        trades,_,summary=execute(f,signals(f),config(),management_plan=p)
        self.assertTrue(trades.empty)
        self.assertIsNotNone(summary['open_position'])
        self.assertEqual(summary['open_position']['target'],summary['open_position']['initial_target'])

    def test_nested_instruction_evidence_is_independent(self):
        f=fixture(); nested={'values':[42]}
        p=plan(f,{1:{1:{'exit_next':True,'detail':nested}}})
        tr,_,_=execute(f,signals(f),config(),management_plan=p)
        self.assertEqual(len(tr),1)
        nested['values'].append(99)
        self.assertEqual(tr.iloc[0].evidence['management_events'][0]['instruction']['detail']['values'],[42])

    def test_boolean_clocks_rejected(self):
        f=fixture(); p=plan(f,{1:{1:{'exit_next':True}}})
        p['available_bar']=p['available_bar'].astype(object)
        p.at[f.index[1],'available_bar']=True
        with self.assertRaises(ValueError): execute(f,signals(f),config(),management_plan=p)

    def test_future_invalid_plan_is_rejected(self):
        f=fixture(); p=plan(f,{1:{1:{'exit_next':True}},3:{1:{'stop':float('nan')}}})
        tr,_,_=execute(f.iloc[:3],signals(f.iloc[:3]),config(),management_plan=p.iloc[:3])
        self.assertEqual(len(tr),1)
        with self.assertRaises(ValueError): execute(f,signals(f),config(),management_plan=p)

class ManagedReview(unittest.TestCase):
    def test_short_bid_instructions_convert_to_ask(self):
        from test_managed_execution import frame, signal, config as mc
        from dataclasses import replace
        from test_managed_execution import m
        f=frame(5); f.loc[f.index[3],['open','high','low','close']]=[9.5,10.,8.,8.8]
        ctx=pd.DataFrame({'phase':['broad_channel']*5,'obstacle_short':[8.5]*5},index=f.index)
        from test_managed_execution import annotations
        tr,ss,_=m.execute_managed(f,signal(f,-1),mc(spread=.2,slippage=.1),ctx,annotations(f))
        self.assertEqual(ss.iloc[0].status,'filled'); self.assertEqual(tr.iloc[0].exit_bar,3)
        self.assertAlmostEqual(tr.iloc[0].exit_price,8.8)

    def test_fixed_and_managed_share_size_and_remote_target(self):
        from test_managed_execution import frame, signal, config as mc, annotations, m
        from dataclasses import replace
        f=frame(5); c=mc(); ctx=pd.DataFrame({'phase':['narrow_channel']*5},index=f.index)
        a=m.execute_managed(f,signal(f),c,ctx,annotations(f),close_at_end=True)
        b=m.execute_managed(f,signal(f),replace(c,mode='fixed'),close_at_end=True)
        self.assertEqual(a[1].iloc[0].status,'filled'); self.assertEqual(b[1].iloc[0].status,'filled')
        self.assertEqual(a[0].iloc[0].target,b[0].iloc[0].target)
        self.assertEqual(a[0].iloc[0].planned_risk_cash,b[0].iloc[0].planned_risk_cash)
        self.assertEqual(a[0].iloc[0].units,b[0].iloc[0].units)

    def test_stop_already_crossed_at_decision(self):
        f=fixture(); p=plan(f,{1:{1:{'stop':102.,'reason':'protected'}}})
        tr,ss,summary=execute(f,signals(f),config(),management_plan=p)
        self.assertEqual(ss.iloc[0].status,'filled')
        self.assertEqual(len(tr),1)
        self.assertEqual(tr.iloc[0].exit_bar,2)
        self.assertEqual(tr.iloc[0].exit_price,101.5)
        self.assertEqual(tr.iloc[0].exit_reason,'management_stop_already_crossed')

    def test_stop_gap_precedes_management_exit(self):
        f=fixture(); f.loc[f.index[2],['open','high','low','close']]=[98.,99.,97.,98.]
        p=plan(f,{1:{1:{'stop':100.,'exit_next':True,'reason':'management'}}})
        tr,ss,_=execute(f,signals(f),config(),management_plan=p)
        self.assertEqual(ss.iloc[0].status,'filled'); self.assertEqual(tr.iloc[0].exit_reason,'stop_gap')
        self.assertEqual(tr.iloc[0].exit_bar,2); self.assertEqual(tr.iloc[0].exit_price,98.)

if __name__=='__main__': unittest.main()
