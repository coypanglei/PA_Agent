import sys, unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import pandas as pd, numpy as np
from types import SimpleNamespace
from pa_engine.core.types import BarFrame,Signal
from pa_engine.features.compute import compute_features
from pa_engine.config import Params
from pa_engine.setups.base import Ctx
from e19_scan_wrapper_extension import make_e19_scan_wrapper

class ScanWrapperTests(unittest.TestCase):
 def setUp(self):
  ts=1700000000000+np.arange(20)*900000
  self.bars=BarFrame(ts=ts.astype('int64'),open=np.full(20,100.),high=np.full(20,102.),low=np.full(20,99.),close=np.full(20,101.),volume=np.ones(20),spread=np.full(20,.1),tf_ms=900000,tick=.01)
  self.p=Params(version='wrapper_test');self.p.setups.trend_pullback.always_in='not_against';self.f=compute_features(self.bars,self.p.features,self.p.regime);self.ctx=Ctx(self.bars,self.f,self.p)
  self.context=pd.DataFrame({'direction':[1]*20,'background':['narrow_channel']*20,'structure_anchor':[99.]*20},index=pd.to_datetime(self.bars.ts,unit='ms',utc=True))
  self.sig=Signal(id='old',setup='range_fade',side=1,entry_type='stop',entry=102.,stop=99.,tp1=105.,tp_remote=111.,ts=int(self.bars.ts[3]+self.bars.tf_ms),expires_ts=int(self.bars.ts[3]+2*self.bars.tf_ms),meta={})
  self.original=lambda ctx,i:[self.sig]
  self.annotations=SimpleNamespace(signals=pd.DataFrame(columns=['bar','signal_id']))
 def test_wrapper_preserves_existing_scan_signals(self):
  audit=[];w=make_e19_scan_wrapper(self.original,self.annotations,self.context,audit)
  self.assertEqual(w(self.ctx,3),[self.sig]);self.assertEqual(audit,[])
 def test_wrapper_does_not_append_without_candidates(self):
  audit=[];w=make_e19_scan_wrapper(self.original,self.annotations,self.context,audit)
  self.assertEqual(len(w(self.ctx,3)),1)
 def test_wrapper_applies_legacy_regime_sides_and_always_in_gates(self):
  class Candidate:
   side=-1; id='new'; setup='trend_pullback'; meta={'pa_candidate_id':2}
  ann=SimpleNamespace(signals=pd.DataFrame([dict(bar=3,signal_id=2)]))
  original=lambda ctx,i:[];ledger=[]
  from unittest.mock import patch
  import e19_scan_wrapper_extension as mod
  with patch.object(mod,'adapt_e19_candidates',return_value=([Candidate()],[{'reason':'submitted'}])):
   self.ctx.f.always_in[3]=1
   self.f.regime[3]=2
   w=make_e19_scan_wrapper(original,ann,self.context,ledger)
   got=w(self.ctx,3)
  self.assertEqual(got,[])
  self.assertEqual(ledger[-1]['reason'],'legacy_setup_always_in_not_against')
 def test_wrapper_rejects_legacy_regime_not_allowed(self):
  class Candidate:
   side=1;id='new';setup='trend_pullback';meta={'pa_candidate_id':3}
  ann=SimpleNamespace(signals=pd.DataFrame([dict(bar=3,signal_id=3)]));ledger=[]
  from unittest.mock import patch
  import e19_scan_wrapper_extension as mod
  self.f.regime[3]=3
  with patch.object(mod,'adapt_e19_candidates',return_value=([Candidate()],[{'reason':'submitted'}])):
   w=make_e19_scan_wrapper(lambda ctx,i:[],ann,self.context,ledger)
   self.assertEqual(w(self.ctx,3),[])
  self.assertEqual(ledger[-1]['reason'],'legacy_setup_regime_disagrees')
 def test_wrapper_appends_candidate_when_legacy_gates_allow(self):
  class Candidate:
   side=1;id='new-ok';setup='trend_pullback';meta={'pa_candidate_id':4,'pa_new_setup':True}
  ann=SimpleNamespace(signals=pd.DataFrame([dict(bar=3,signal_id=4)]));ledger=[]
  from unittest.mock import patch
  import e19_scan_wrapper_extension as mod
  self.f.regime[3]=1;self.ctx.f.always_in[3]=1
  with patch.object(mod,'adapt_e19_candidates',return_value=([Candidate()],[{'reason':'submitted'}])):
   w=make_e19_scan_wrapper(lambda ctx,i:[],ann,self.context,ledger)
   out=w(self.ctx,3)
  self.assertEqual(len(out),1);self.assertTrue(out[0].meta['pa_new_setup'])
  self.assertEqual(out[0].meta['pa_legacy_regime'],'trend_up')
 def test_wrapper_does_not_modify_base_params(self):
  old=(self.p.setups.trend_pullback.enabled,list(self.p.setups.trend_pullback.regimes))
  w=make_e19_scan_wrapper(self.original,self.annotations,self.context,[]);w(self.ctx,3)
  self.assertEqual((self.p.setups.trend_pullback.enabled,list(self.p.setups.trend_pullback.regimes)),old)


class NativeScanTests(ScanWrapperTests):
 def test_native_wrapper_includes_candidates_without_legacy_setup_prefilters(self):
  from e19_scan_wrapper_extension import make_e19_native_scan_wrapper
  from unittest.mock import patch
  import e19_scan_wrapper_extension as mod
  cand=Signal(id='native-ok',setup='video_second_entry_native',side=1,entry_type='stop',entry=102.,stop=96.,tp1=105.,tp_remote=111.,ts=int(self.bars.ts[3]+self.bars.tf_ms),expires_ts=int(self.bars.ts[3]+2*self.bars.tf_ms),meta={'pa_native_e19_geometry':True,'pa_candidate_id':7,'pa_e19_background':'narrow_channel'})
  audit=[{'signal_id':'native-ok','reason':'submitted'}]
  ann=SimpleNamespace(signals=pd.DataFrame([dict(bar=3,signal_id=7)]))
  ledger=[]
  with patch.object(mod,'adapt_e19_native',return_value=([cand],audit)):
   w=make_e19_native_scan_wrapper(lambda ctx,i:[],ann,ledger)
   out=w(self.ctx,3)
  self.assertEqual(len(out),1);self.assertEqual(out[0].id,'native-ok')
  self.assertEqual(ledger[0]['reason'],'submitted')
 def test_native_wrapper_keeps_audit_and_rejects_other_pa_background(self):
  from e19_scan_wrapper_extension import make_e19_native_scan_wrapper
  from unittest.mock import patch
  import e19_scan_wrapper_extension as mod
  cand=Signal(id='native-range',setup='video_second_entry_native',side=1,entry_type='stop',entry=102.,stop=96.,tp1=105.,tp_remote=111.,ts=int(self.bars.ts[3]+self.bars.tf_ms),expires_ts=int(self.bars.ts[3]+2*self.bars.tf_ms),meta={'pa_native_e19_geometry':True,'pa_candidate_id':8,'pa_e19_background':'range'})
  audit=[{'signal_id':'native-range','reason':'submitted'}]
  ann=SimpleNamespace(signals=pd.DataFrame([dict(bar=3,signal_id=8)]))
  ledger=[]
  with patch.object(mod,'adapt_e19_native',return_value=([cand],audit)):
   w=make_e19_native_scan_wrapper(lambda ctx,i:[],ann,ledger)
   out=w(self.ctx,3)
  self.assertEqual(out,[])
  self.assertEqual(ledger[0]['reason'],'e19_pa_background_not_enabled')

if __name__=='__main__':unittest.main(verbosity=2)