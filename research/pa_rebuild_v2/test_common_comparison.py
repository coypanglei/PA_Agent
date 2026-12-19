"""Standalone unittest. No pytest or application settings."""
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import unittest
from types import SimpleNamespace
import numpy as np
import pandas as pd
from run_common_comparison import (common_masks, common_config, run_group,
    prepare_h2, prefix_check, normalize_input_frame, SIGNAL_COLUMNS)
from pa_engine.config import Params
from pa_engine.price_action.features import build_features

def frame(n=9):
    ts=pd.Timestamp('2024-01-01T00:00Z').value//1000000+np.arange(n)*900000
    f=normalize_input_frame(pd.DataFrame(dict(ts=ts,open=100.,high=101.,low=99.,close=100.,spread=20.)),source_spread_unit='points',point=.01,tf_ms=900000)
    b=build_features(f,common_config().features)
    b['ts']=f.ts
    b.attrs.update(f.attrs)
    return b

def signal(f, side=1, bar=0):
    return dict(signal_id=100+bar,bar=bar,time=f.index[bar],setup='unit',side=side,
        entry=100.5 if side==1 else 99.5,stop=98. if side==1 else 102.,
        target=125.5 if side==1 else 74.5,expiry_bar=bar+1,background='unit',evidence={},
        rule_ids=(),status='pending',status_reason='',fill_bar=np.nan,initial_risk=np.nan)

class ComparisonTests(unittest.TestCase):
    def test_close_session_boundaries(self):
        p=Params(version='unit')
        p.session.entry_start='09:00'
        p.session.entry_end='16:00'
        p.session.tz_offset_hours=8.
        f=frame(34)
        m=common_masks(f,p,begin=0,end=34)
        self.assertFalse(m.session_allowed.iloc[2])
        self.assertTrue(m.session_allowed.iloc[3])
        self.assertTrue(m.session_allowed.iloc[30])
        self.assertFalse(m.session_allowed.iloc[31])
    def test_next_bar_fill_and_short_spread_once(self):
        f=frame()
        for side in (1,-1):
            q=pd.DataFrame([signal(f,side)],columns=SIGNAL_COLUMNS)
            t,s,r=run_group(f,q,begin=0,end=len(f),close_at_end=False)
            self.assertEqual(s.iloc[0].status,'filled')
            self.assertEqual(s.iloc[0].fill_bar,1)
            self.assertEqual(r['filled'],1)
            self.assertEqual(r['nonfilled'],0)
            self.assertEqual(len(t),0)
            self.assertIsNotNone(r['open_position'])
            self.assertAlmostEqual(r['open_position']['initial_stop'],98. if side==1 else 102.2)
    def test_h2_retains_nonh2_invalid_and_session(self):
        f=frame()
        rows=[]
        for i in range(4):
            q=signal(f,bar=i)
            q.update(trade_eligible=i!=0,attempt_number=1 if i==0 else 2,initial_risk=2.)
            rows.append(q)
        rows[1]['stop']=np.nan
        mask=pd.DataFrame({'eligible':[True,True,False,True]+[False]*5},index=f.index)
        ledger,q=prepare_h2(SimpleNamespace(signals=pd.DataFrame(rows)),mask,begin=0,end=9)
        self.assertEqual(ledger.common_selection_status.tolist(),['non_h2','invalid','session','submitted'])
        self.assertEqual(q.signal_id.tolist(),[103])
        self.assertEqual(len(ledger),4)
    def test_prefix_execution(self):
        f=frame()
        q=pd.DataFrame([signal(f)],columns=SIGNAL_COLUMNS)
        full={'unit':run_group(f,q,begin=0,end=9)}
        check=prefix_check(f,{'unit':q},full,cut=5,begin=0)
        self.assertTrue(check['unit']['equal'])

if __name__=='__main__':
    unittest.main(verbosity=2)
