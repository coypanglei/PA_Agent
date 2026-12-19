import sys, unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import pandas as pd
from types import SimpleNamespace
from pa_engine.config import Params
from pa_engine.core.types import BarFrame
from pa_engine.features.compute import compute_features
from pa_engine.setups.base import Ctx
from e19_legacy_adapter import adapt_e19_candidates

class AdapterTests(unittest.TestCase):
 def context(self):
  import numpy as np
  ts=1700000000000+np.arange(20)*900000
  b=BarFrame(ts=ts.astype('int64'),open=np.full(20,100.),high=np.full(20,102.),low=np.full(20,99.),close=np.full(20,101.),volume=np.ones(20),spread=np.full(20,.1),tf_ms=900000,tick=.01)
  p=Params(version='e19_adapter_test');f=compute_features(b,p.features,p.regime)
  return Ctx(bars=b,f=f,p=p)
 def annotations(self, close_ms, expiry=4, eligible=True, attempt=2):
  idx=pd.DatetimeIndex([pd.Timestamp(1700000000000+3*900000,unit='ms',tz='UTC')])
  q=SimpleNamespace(signals=pd.DataFrame([dict(signal_id=4,bar=3,time=idx[0],setup='video_second_entry',side=1,entry=102.01,stop=99.0,target=108.03,expiry_bar=expiry,background='narrow_channel',evidence={'source':'unit'},rule_ids=('E19.TEST',),status='pending',status_reason='',fill_bar=None,initial_risk=3.01,attempt_number=attempt,trade_eligible=eligible,available_close=pd.Timestamp(close_ms,unit='ms',tz='UTC'))]))
  return q
 def test_candidate_maps_close_to_next_bar_only_legacy_signal(self):
  c=self.context(); i=3; close=int(c.bars.ts[i]+c.bars.tf_ms)
  sigs,audit=adapt_e19_candidates(self.annotations(close),c,i)
  self.assertEqual(len(sigs),1);s=sigs[0]
  self.assertEqual(s.entry_type,'stop');self.assertEqual(s.ts,close);self.assertEqual(s.expires_ts,close+c.bars.tf_ms)
  self.assertEqual(s.setup,'trend_pullback');self.assertEqual(s.meta['pa_source_setup'],'video_second_entry');self.assertTrue(s.meta['pa_new_setup'])
  self.assertEqual(audit[0]['reason'],'submitted')
 def test_first_attempt_is_audit_only(self):
  c=self.context();close=int(c.bars.ts[3]+c.bars.tf_ms)
  sigs,audit=adapt_e19_candidates(self.annotations(close,attempt=1,eligible=False),c,3)
  self.assertEqual(sigs,[]);self.assertEqual(audit[0]['reason'],'not_second_attempt')
 def test_unknown_or_misaligned_close_never_submits(self):
  c=self.context();close=int(c.bars.ts[3]+c.bars.tf_ms)
  sigs,a=adapt_e19_candidates(self.annotations(close-1),c,3);self.assertEqual(sigs,[]);self.assertEqual(a[0]['reason'],'legacy_close_time_mismatch')
  q=self.annotations(close);q.signals.loc[0,'available_close']=pd.NaT
  sigs,a=adapt_e19_candidates(q,c,3);self.assertEqual(sigs,[]);self.assertEqual(a[0]['reason'],'close_time_unknown')
 def test_longer_expiry_is_unsupported(self):
  c=self.context();close=int(c.bars.ts[3]+c.bars.tf_ms)
  sigs,a=adapt_e19_candidates(self.annotations(close,expiry=6),c,3);self.assertEqual(sigs,[]);self.assertEqual(a[0]['reason'],'candidate_not_next_bar_only')
 def test_prefix_has_no_future_annotation_input(self):
  c=self.context();close=int(c.bars.ts[3]+c.bars.tf_ms)
  q=self.annotations(close);sigs,_=adapt_e19_candidates(q,c,3)
  c2=self.context();sigs2,_=adapt_e19_candidates(q,c2,3)
  self.assertEqual([(s.id,s.ts,s.expires_ts,s.entry,s.stop,s.tp_remote) for s in sigs],[(s.id,s.ts,s.expires_ts,s.entry,s.stop,s.tp_remote) for s in sigs2])


class NativeAdapterTests(unittest.TestCase):
 def test_native_preserves_e19_stop_and_uses_legacy_targets(self):
  from e19_legacy_adapter import adapt_e19_native
  c=self.context() if hasattr(self,'context') else AdapterTests().context()
  close=int(c.bars.ts[3]+c.bars.tf_ms);q=AdapterTests().annotations(close)
  sigs,audit=adapt_e19_native(q,c,3)
  self.assertEqual(len(sigs),1);s=sigs[0]
  self.assertEqual((s.entry,s.stop,s.setup),(102.01,99.0,'video_second_entry_native'))
  self.assertAlmostEqual(s.risk,3.01);self.assertTrue(s.meta['pa_native_e19_geometry'])
  self.assertEqual(s.meta['pa_e19_target_reference'],108.03)
  self.assertEqual(audit[0]['reason'],'submitted')
 def test_native_does_not_apply_old_max_stop_cap(self):
  from e19_legacy_adapter import adapt_e19_native
  c=AdapterTests().context();close=int(c.bars.ts[3]+c.bars.tf_ms)
  q=AdapterTests().annotations(close);q.signals.loc[0,'stop']=80.
  sigs,_=adapt_e19_native(q,c,3);self.assertEqual(len(sigs),1);self.assertEqual(sigs[0].stop,80.)



 def test_native_prefix_stability(self):
  from e19_legacy_adapter import adapt_e19_native
  c=AdapterTests().context();close=int(c.bars.ts[3]+c.bars.tf_ms);q=AdapterTests().annotations(close)
  a,_=adapt_e19_native(q,c,3);b,_=adapt_e19_native(q,AdapterTests().context(),3)
  self.assertEqual([(x.id,x.entry,x.stop,x.tp1,x.tp_remote) for x in a],[(x.id,x.entry,x.stop,x.tp1,x.tp_remote) for x in b])

if __name__=='__main__':unittest.main(verbosity=2)