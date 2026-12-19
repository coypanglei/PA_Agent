import sys, unittest
from pathlib import Path
from types import SimpleNamespace
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import numpy as np, pandas as pd
from pa_engine.config import Params
from pa_engine.core.types import BarFrame
from pa_engine.features.compute import compute_features
from pa_engine.setups.base import Ctx
from legacy_semantic_overlay import (LegacySemanticConfig,LegacySemanticFilter,expected_fill_quote,pending_semantic_recheck)

class SemanticTests(unittest.TestCase):
 def setUp(self):
  idx=pd.date_range('2024-01-01',periods=10,freq='15min',tz='UTC')
  ts=np.asarray(idx.view('int64')//1_000_000,dtype='int64')
  b=BarFrame(ts=ts,open=np.full(10,100.),high=np.full(10,102.),low=np.full(10,98.),close=np.full(10,100.),volume=np.ones(10),spread=np.full(10,.1),tf_ms=900000,tick=.01)
  p=Params(version='semantic_test');p.costs.default_spread=.1;p.costs.spread_add=0.;p.costs.slippage_atr=.02
  self.ctx=Ctx(bars=b,f=compute_features(b,p.features,p.regime),p=p)
  self.obs=pd.DataFrame([dict(direction=1,background='narrow_channel',structure_anchor=99.,evidence={'range_bounds':(95.,103.),'last_slow_high':{'price':104.,'confirmed_bar':1},'last_slow_low':None}) for _ in range(10)],index=idx)
  self.sig=SimpleNamespace(id='s',setup='trend_pullback',side=1,entry_type='stop',entry=101.,stop=99.,tp1=105.,tp_remote=112.,zone_id=None,meta={})
  self.cfg=LegacySemanticConfig(gate_space=True,recheck_pending=True,recheck_space=True,min_space_atr=.5)
 def test_expected_fill_uses_spread_and_lagged_slippage(self):
  q,sp,sl=expected_fill_quote(self.sig,self.ctx,3);self.assertAlmostEqual(sp,.1);self.assertAlmostEqual(sl,.08);self.assertAlmostEqual(q,101.18)
  # ATR is 4 on this fixture, so .02 ATR slippage is .08; long stop pays ask/spread plus slippage.
 def test_short_target_converts_ask_to_bid_coordinate(self):
  from legacy_semantic_overlay import space_assessment
  sig=SimpleNamespace(id='sh',setup='failed_breakout',side=-1,entry_type='stop',entry=100.,stop=102.,tp1=98.,tp_remote=95.,zone_id=None,meta={})
  a=space_assessment(sig,self.ctx,3,{'evidence':{}},self.cfg);self.assertAlmostEqual(a['fill_quote'],99.92);self.assertAlmostEqual(a['effective_target'],94.9);self.assertAlmostEqual(a['space'],5.02)
 def test_space_uses_expected_fill_and_known_obstacle(self):
  g=LegacySemanticFilter(self.obs,self.cfg);reason=g(self.sig,self.ctx,3)
  self.assertEqual(reason,'pa_expected_fill_space_insufficient');self.assertAlmostEqual(self.sig.meta['pa_semantic']['expected_fill_quote'],101.18)
  self.assertEqual(self.sig.meta['pa_semantic']['entry_kind'],'pullback_stop')
 def test_breakout_and_pullback_kinds_are_separate(self):
  a=SimpleNamespace(id='bp',setup='breakout_retest',side=1,entry_type='stop',entry=101.,stop=99.,tp1=105.,tp_remote=112.,zone_id=None,meta={})
  g=LegacySemanticFilter(self.obs,LegacySemanticConfig(gate_space=False));g(a,self.ctx,3);self.assertEqual(a.meta['pa_semantic']['entry_kind'],'breakout_retest_stop')
 def test_pending_premise_recheck_cancels_after_close_break(self):
  sig=SimpleNamespace(id='s',setup='trend_pullback',side=1,entry=101.,stop=99.,tp1=105.,tp_remote=112.,meta={'pa_semantic':{'premise_break_level':100.,'premise_source':'unit'}})
  detail,reason=pending_semantic_recheck(sig,self.obs,self.ctx,3,99.9,self.cfg)
  self.assertEqual(reason,'pa_pending_premise_broken');self.assertEqual(detail['close'],99.9)
 def test_pending_space_recheck_cancels_when_latest_obstacle_shrinks(self):
  sig=SimpleNamespace(id='s',setup='trend_pullback',side=1,entry=101.,stop=99.,tp1=105.,tp_remote=112.,meta={'pa_semantic':{'premise_break_level':90.,'premise_source':'unit'}})
  obs=self.obs.copy();obs.at[obs.index[4],'evidence']={'range_bounds':(95.,103.)}
  detail,reason=pending_semantic_recheck(sig,obs,self.ctx,4,100.,LegacySemanticConfig(min_space_atr=10.,recheck_space=True))
  self.assertEqual(reason,'pa_pending_space_failed');self.assertLess(detail['space'],detail['required_space'])
if __name__=='__main__':unittest.main(verbosity=2)
