import sys, unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import pandas as pd
from types import SimpleNamespace
from legacy_pa_overlay import LegacyPAConfig, LegacyPAPermissionFilter, PAOpportunityFilter, spread_points_to_capped_price, build_legacy_pa_filter
from run_legacy_pa_overlay import lagged_tier_gap_scaled
class FilterTests(unittest.TestCase):
 def setUp(self):
  idx=pd.date_range('2024-01-01',periods=5,freq='15min',tz='UTC')
  self.obs=pd.DataFrame({'direction':[0,1,1,1,1], 'background':['transition','breakout','narrow_channel','broad_channel','range']},index=idx)
  self.f=LegacyPAPermissionFilter(self.obs); self.ctx=SimpleNamespace()
  self.sig=lambda side:SimpleNamespace(side=side,meta={},id='unit-'+str(side),setup='unit')
 def test_neutral_default_is_nonrestrictive(self): self.assertIsNone(self.f(self.sig(-1),self.ctx,0))
 def test_opposing_protected_structure_is_vetoed(self):
  self.assertEqual(self.f(self.sig(-1),self.ctx,1),'pa_against_protected_structure')
  self.assertIsNone(self.f(self.sig(1),self.ctx,1))
 def test_both_channel_sides_are_checked(self):
  self.assertEqual(self.f(self.sig(-1),self.ctx,2),'pa_against_protected_structure')
  self.assertIsNone(self.f(self.sig(1),self.ctx,3))
 def test_range_fade_remains_permitted(self): self.assertIsNone(self.f(self.sig(-1),self.ctx,4))
 def test_policy_switches_are_explicit(self):
  f=LegacyPAPermissionFilter(self.obs,LegacyPAConfig(allow_neutral=False,allow_range_fades=False))
  self.assertEqual(f(self.sig(1),self.ctx,0),'pa_neutral_unpermissioned')
  self.assertEqual(f(self.sig(1),self.ctx,4),'pa_range_disabled')
 def test_veto_records_close_time_evidence(self):
  sig=self.sig(-1); sig.meta={}
  self.assertEqual(self.f(sig,self.ctx,1),'pa_against_protected_structure')
  self.assertEqual(sig.meta['pa_overlay']['available_bar'],1)
  self.assertEqual(sig.meta['pa_overlay']['direction_permission'],1)
  self.assertEqual(sig.meta['pa_overlay']['phase'],'breakout')
  self.assertEqual(len(self.f.veto_ledger),1)
  self.assertEqual(self.f.veto_ledger[0]['reason'],'pa_against_protected_structure')
 def test_spread_points_convert_once_fill_missing_and_cap(self):
  import numpy as np
  got=spread_points_to_capped_price([5,20,0,np.nan,-1],point=.01,cap=.10)
  self.assertEqual(got.tolist(),[.05,.10,.10,.10,.10])
 def test_context_prefix_is_causal(self):
  import numpy as np
  idx=pd.date_range('2024-01-01',periods=180,freq='15min',tz='UTC')
  rng=np.random.default_rng(19); change=rng.normal(0,.45,180)
  op=2000+np.r_[0,np.cumsum(change[:-1])]; cl=op+change
  frame=pd.DataFrame({'open':op,'high':np.maximum(op,cl)+.2,'low':np.minimum(op,cl)-.2,'close':cl},index=idx)
  _,full=build_legacy_pa_filter(frame)
  cut=120; _,prefix=build_legacy_pa_filter(frame.iloc[:cut])
  pd.testing.assert_frame_equal(prefix,full.iloc[:cut],check_exact=True)
 def test_lagged_tier_gap_ignores_current_bar_atr(self):
  import numpy as np
  f=SimpleNamespace(atr=np.array([2.,4.,100.]))
  seen=[]
  def original(ex,pos,features,i):
   seen.append(float(features.atr[i]));return float(features.atr[i])
  out=lagged_tier_gap_scaled(None,None,f,2,original)
  self.assertEqual(out,4.)
  self.assertEqual(f.atr.tolist(),[2.,4.,100.])
 def test_structure_target_uses_only_confirmed_obstacle_and_keeps_risk(self):
  import numpy as np
  idx=self.obs.index
  rows=[]
  for i in range(5):
   ev={'slow_direction':1,'range_bounds':(95.,110.),'last_slow_high':{'price':107.,'confirmed_bar':i-1,'event_id':7},'last_slow_low':None,'protection_confirmed_bar':i-2,'anchor_source':'slow_protected_pivot'}
   rows.append({'direction':1,'background':'narrow_channel','evidence':ev})
  obs=pd.DataFrame(rows,index=idx);g=PAOpportunityFilter(obs,'structure_target')
  sig=SimpleNamespace(side=1,id='t',setup='unit',entry=100.,stop=95.,tp1=105.,tp_remote=150.,meta={})
  ctx=SimpleNamespace(f=SimpleNamespace(atr=np.array([1.,1.,1.,1.,1.])))
  self.assertIsNone(g(sig,ctx,3));self.assertEqual(sig.tp_remote,107.)
  self.assertEqual(sig.side*(sig.entry-sig.stop),5.)
  self.assertTrue(sig.meta['pa_rule_family']['target_order_preserved'])
  self.assertEqual(g.ledger[-1]['decision_evidence']['target_before'],150.)
  self.assertEqual(g.ledger[-1]['decision_evidence']['target_after'],107.)
 def test_range_midpoint_target_changes_runner_only_when_known_and_after_tp1(self):
  ev={'range_bounds':(90.,110.)}
  obs=pd.DataFrame({'direction':[0]*5,'background':['range']*5,'evidence':[ev]*5},index=self.obs.index)
  g=PAOpportunityFilter(obs,'range_midpoint_target')
  sig=SimpleNamespace(side=1,id='mid',setup='range_fade',entry=95.,stop=93.,tp1=100.,tp_remote=115.,meta={})
  self.assertIsNone(g(sig,self.ctx,2));self.assertEqual(sig.tp_remote,100.)
  self.assertEqual((sig.entry,sig.stop,sig.tp1),(95.,93.,100.))
  self.assertEqual(g.ledger[-1]['decision_evidence']['known_midpoint'],100.)
  sig2=SimpleNamespace(side=1,id='mid2',setup='range_fade',entry=95.,stop=93.,tp1=101.,tp_remote=115.,meta={})
  g(sig2,self.ctx,2);self.assertEqual(sig2.tp_remote,115.)
 def test_space_gate_uses_cost_and_known_obstacle(self):
  import numpy as np
  ev={'range_bounds':(99.,100.25),'last_slow_high':None,'last_slow_low':None}
  obs=pd.DataFrame({'direction':[1]*5,'background':['range']*5,'evidence':[ev]*5},index=self.obs.index)
  g=PAOpportunityFilter(obs,'space_gate',min_space_atr=.5)
  ctx=SimpleNamespace(f=SimpleNamespace(atr=np.array([1.]*5)),bars=SimpleNamespace(spread=np.array([.1]*5)))
  sig=SimpleNamespace(side=1,id='s',setup='range_fade',entry=100.,stop=99.,tp_remote=110.,meta={})
  self.assertEqual(g(sig,ctx,2),'pa_insufficient_known_space')
  self.assertEqual(sig.meta['pa_rule_family']['nearest_obstacle'],100.25)
  self.assertAlmostEqual(g.ledger[-1]['decision_evidence']['gross_space'],.15)
  self.assertEqual(g.ledger[-1]['decision_evidence']['required_space'],.5)
 def test_phase_risk_writes_only_multiplier_metadata(self):
  sig=self.sig(1);sig.entry=100.;sig.stop=99.;sig.meta={}
  g=PAOpportunityFilter(self.obs,'phase_risk')
  before=(sig.entry,sig.stop)
  self.assertIsNone(g(sig,self.ctx,3));self.assertEqual(sig.meta['floor_risk_mult'],.6)
  self.assertEqual((sig.entry,sig.stop),before)
 def test_cash_metric_config_is_serializable(self):
  from pa_engine.backtest.money import MoneyConfig
  import json
  cfg=MoneyConfig(start_equity=4000.,risk_pct=1.,tp1_frac=.2,max_overshoot=2.,commission_per_lot=0.,compound=True,leverage=100.)
  payload={'cash_config':cfg.__dict__}
  rebuilt=MoneyConfig(**json.loads(json.dumps(payload))['cash_config'])
  self.assertEqual(rebuilt.start_equity,4000.)
  self.assertTrue(rebuilt.compound)
 def test_index_alignment_is_required(self):
  with self.assertRaises(ValueError): LegacyPAPermissionFilter(self.obs.iloc[::-1])
 def test_phase_risk_multiplier_composes_with_legacy_always_in(self):
  import numpy as np
  from pa_engine.config import Params
  from pa_engine.risk.sizing import risk_multiplier
  params=Params(version='unit')
  params.risk.always_in_sizing.enabled=True
  params.risk.always_in_sizing.with_mult=.7
  sig=self.sig(1);sig.setup='unit';sig.entry=100.;sig.stop=99.;sig.meta={'features':{'always_in':1}}
  filt=PAOpportunityFilter(self.obs,'phase_risk')
  ctx=SimpleNamespace(f=SimpleNamespace(atr=np.array([1.]*5)))
  self.assertIsNone(filt(sig,ctx,3))
  self.assertAlmostEqual(risk_multiplier(params,sig),.42)
if __name__=='__main__': unittest.main(verbosity=2)
