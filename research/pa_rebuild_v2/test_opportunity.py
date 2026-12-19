import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import unittest
import pandas as pd
from pa_engine.price_action.opportunity import OpportunityConfig,audit_opportunities
from pa_engine.price_action.config import ExecutionConfig

def fixture():
    f=pd.DataFrame(dict(open=[10.]*4,high=[10.5]*4,low=[9.5]*4,close=[10.]*4,spread=[.1]*4),index=pd.date_range("2025-01-01",periods=4,freq="h"))
    s=pd.DataFrame([dict(signal_id=0,bar=1,side=1,entry=10.6,stop=9.,target=26.6)])
    p=pd.DataFrame([dict(available_bar=i,effective_bar=i+1,instructions={1:{"target":11.4,"target_event_ids":(42,)}}) for i in range(4)],index=f.index)
    return f,s,p

class OpportunityTests(unittest.TestCase):
    def test_remote_target_cannot_hide_known_obstacle(self):
        f,s,p=fixture();out=audit_opportunities(f,s,p,ExecutionConfig(),OpportunityConfig(average_bar_period=2))
        self.assertFalse(out.iloc[0].eligible);self.assertEqual(out.iloc[0].reason,"insufficient_net_reward_risk")
        self.assertAlmostEqual(out.iloc[0].effective_target,11.4)
    def test_eligible_space_and_source(self):
        f,s,p=fixture()
        for row in p.instructions:row[1]["target"]=14.
        out=audit_opportunities(f,s,p,ExecutionConfig(),OpportunityConfig(average_bar_period=2))
        self.assertTrue(out.iloc[0].eligible);self.assertEqual(out.iloc[0].source_event_ids,(42,))
    def test_future_plan_and_quotes_irrelevant(self):
        f,s,p=fixture();cfg=OpportunityConfig(average_bar_period=2)
        before=audit_opportunities(f,s,p,ExecutionConfig(),cfg)
        f.iloc[2:]*=4
        for i in range(2,4):p.iloc[i].instructions[1]["target"]=100.
        pd.testing.assert_frame_equal(before,audit_opportunities(f,s,p,ExecutionConfig(),cfg))
    def test_mirror_costs(self):
        f,s,p=fixture();cfg=OpportunityConfig(average_bar_period=2)
        a=audit_opportunities(f,s,p,ExecutionConfig(slippage=.02,commission_per_unit=.01),cfg).iloc[0]
        m=f.copy();m.open=-f.open;m.close=-f.close;m.high=-f.low;m.low=-f.high
        q=s.copy();q.side=-1;q.entry=-s.entry;q.stop=-s.stop;q.target=-s.target
        for i in range(4):p.at[p.index[i],"instructions"]={-1:{"target":-11.4}}
        b=audit_opportunities(m,q,p,ExecutionConfig(slippage=.02,commission_per_unit=.01),cfg).iloc[0]
        self.assertAlmostEqual(a.planned_unit_risk,b.planned_unit_risk);self.assertAlmostEqual(a.planned_unit_reward,b.planned_unit_reward)
    def test_failed_premise_and_obstacle_behind_entry(self):
        f,s,p=fixture();cfg=OpportunityConfig(average_bar_period=2)
        p.iloc[1].instructions[1]["exit_next"]=True
        self.assertEqual(audit_opportunities(f,s,p,ExecutionConfig(),cfg).iloc[0].reason,"premise_already_failed")
        p.iloc[1].instructions[1]["exit_next"]=False
        p.iloc[1].instructions[1]["target"]=10.
        self.assertEqual(audit_opportunities(f,s,p,ExecutionConfig(),cfg).iloc[0].reason,"obstacle_at_or_before_entry")


    def test_space_uses_expected_fill_not_raw_order_price(self):
        f,s,p=fixture();p.iloc[1].instructions[1]['target']=10.9
        out=audit_opportunities(f,s,p,ExecutionConfig(slippage=.1),OpportunityConfig(min_average_bar_space=0,min_net_reward_risk=0,average_bar_period=2))
        r=out.iloc[0]
        # Fixture has spread .1; planned entry includes spread+slippage, exit_target includes sell-side slippage.
        self.assertAlmostEqual(r.planned_entry,10.6+.1+.1)
        self.assertAlmostEqual(r.effective_target,10.9)
        self.assertAlmostEqual(r.gross_target_space,.3)
        self.assertAlmostEqual(r.planned_fill_space,0.)
    def test_space_gate_rejects_when_only_raw_order_space_is_sufficient(self):
        f,s,p=fixture();s['entry_kind']='pullback_stop';s['target_basis']='structure_R';p.iloc[1].instructions[1]['target']=11.7
        out=audit_opportunities(f,s,p,ExecutionConfig(slippage=.1),OpportunityConfig(min_average_bar_space=1,min_net_reward_risk=0,average_bar_period=2))
        r=out.iloc[0]
        # Raw order-price space is 1.1 bars, but planned-fill space is only .8 bars.
        self.assertAlmostEqual(r.gross_target_space,1.1)
        self.assertAlmostEqual(r.planned_fill_space,.8)
        self.assertFalse(r.eligible);self.assertEqual(r.reason,'insufficient_average_bar_space')
        self.assertEqual(r.entry_kind,'pullback_stop');self.assertEqual(r.target_basis,'structure_R')

    def test_unknowns_and_validation(self):
        f,s,p=fixture()
        with self.assertRaises(ValueError):OpportunityConfig(average_bar_period=True)
        broken=p.copy();broken["effective_bar"]=broken.effective_bar.astype(object);broken.at[f.index[0],"effective_bar"]=True
        q=s.copy();q.bar=0
        with self.assertRaises(ValueError):audit_opportunities(f,q,broken,ExecutionConfig())
        fractional=s.copy();fractional.side=.5
        with self.assertRaises(ValueError):audit_opportunities(f,fractional,p,ExecutionConfig())
        for i in range(4):p.at[p.index[i],"instructions"]={1:{"target":None}}
        out=audit_opportunities(f,s,p,ExecutionConfig(),OpportunityConfig(average_bar_period=2))
        self.assertEqual(out.iloc[0].reason,"known_obstacle_unavailable")
        self.assertFalse(out.iloc[0].eligible)

if __name__=="__main__":unittest.main()