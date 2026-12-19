import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import unittest
import pandas as pd
from test_price_action import pa,bars,signals,config
from review_price_action.execution import execute

def plan(f,changes):
    rows=[]
    for i in range(len(f)):
        rows.append(dict(available_bar=i,effective_bar=i+1,instructions=changes.get(i,{})))
    return pd.DataFrame(rows,index=f.index)

def fixture():
    f=bars([(100,100.5,99.5,100),(100,102,99.5,101.5),(101.5,103,100,102),(102,103,100.5,101)])
    return pa.build_features(f,pa.FeatureConfig())

class HookTests(unittest.TestCase):
    def test_no_plan_matches_prior_snapshot(self):
        namespace={"__name__":"review_price_action.old_execution","__package__":"review_price_action"}
        snapshot=Path(__file__).with_name("execution_before_management.py.snapshot")
        exec(compile(snapshot.read_text(encoding="utf-8"),str(snapshot),"exec"),namespace)
        f=fixture();ss=signals(f);cfg=config()
        old=namespace["execute"](f,ss,cfg,True);new=execute(f,ss,cfg,True)
        pd.testing.assert_frame_equal(old[0],new[0]);pd.testing.assert_frame_equal(old[1],new[1])
        for k in ("final_equity","realized_pnl","closed_trades"):self.assertEqual(old[2][k],new[2][k])
    def test_stop_only_next_bar_and_original_risk_preserved(self):
        f=fixture();ss=signals(f)
        p=plan(f,{2:{1:{"stop":101.,"source_event_ids":(42,),"reason":"protected"}}})
        trades,_,_=execute(f,ss,config(),management_plan=p)
        self.assertEqual(trades.iloc[0].exit_bar,3)
        self.assertEqual(trades.iloc[0].exit_price,101.)
        self.assertEqual(trades.iloc[0].planned_risk_cash,100.)
        self.assertEqual(trades.iloc[0].stop,99.)
        self.assertEqual(trades.iloc[0].evidence["management_events"][0]["effective_bar"],3)
        self.assertEqual(ss.iloc[0].evidence,{})
    def test_exit_next_open_not_same_close(self):
        f=fixture();p=plan(f,{1:{1:{"exit_next":True,"reason":"structure_failed"}}})
        tr,_,_=execute(f,signals(f),config(),management_plan=p)
        self.assertEqual(tr.iloc[0].exit_bar,2);self.assertEqual(tr.iloc[0].exit_price,101.5)
        self.assertEqual(tr.iloc[0].exit_reason,"structure_failed")
    def test_target_change_applies_next_bar(self):
        f=fixture();p=plan(f,{1:{1:{"target":102.5,"reason":"range_edge"}}})
        tr,_,_=execute(f,signals(f),config(),management_plan=p)
        self.assertEqual(tr.iloc[0].exit_bar,2);self.assertEqual(tr.iloc[0].exit_price,102.5)
    def test_plan_clock_and_input_validation(self):
        f=fixture();p=plan(f,{})
        for bad in (p.iloc[::-1],p.assign(effective_bar=0),p.assign(instructions=None)):
            with self.assertRaises(ValueError):execute(f,signals(f),config(),management_plan=bad)
        with self.assertRaises(ValueError):execute(f,signals(f),config(),management_plan=plan(f,{0:{1:{"stop":float("nan")}}}))
    def test_suffix_cannot_change_past_managed_trades(self):
        f=fixture();p=plan(f,{1:{1:{"exit_next":True,"reason":"premise"}}})
        full=execute(f,signals(f),config(),management_plan=p)[0]
        short=execute(f.iloc[:3],signals(f.iloc[:3]),config(),management_plan=p.iloc[:3])[0]
        pd.testing.assert_frame_equal(full,short)

if __name__=="__main__":unittest.main()
