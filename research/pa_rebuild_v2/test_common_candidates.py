"""Standalone unittest entry, no pytest/conftest/application settings."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent / '_pydeps'), str(Path(__file__).resolve().parent)]
import unittest
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS
import numpy as np
import pandas as pd
from common_candidates import (normalize_input_frame, expiry_bar_for_timestamp,
    extract_legacy_main_candidates, execute_common_fixed, ledger_to_signals,
    TERMINAL_EXTRACTION, SIGNAL_COLUMNS)


def frame(n=8, gap=False):
    ts = pd.Timestamp('2024-01-01', tz='UTC').value // 1_000_000 + np.arange(n)*900000
    if gap:
        ts[3:] += 2*86400000
    return normalize_input_frame(pd.DataFrame(dict(ts=ts,open=100.,high=101.,low=99.,close=100.,spread=20.)),
                                 source_spread_unit='points',point=.01,tf_ms=900000)


def bars(f):
    return NS(ts=f.ts.to_numpy(),spread=f.spread.to_numpy(),tf_ms=900000)


def params():
    return NS(session=NS(tz_offset_hours=0,entry_start='00:00',entry_end='23:59',flat_at=None,skip_events=[]),
              setups=NS(max_stop_atr=3.))


def signal(i, f, **kw):
    d=dict(id='original',setup='range_fade',side=1,entry_type='stop',entry=102.,stop=100.,tp1=104.,
           tp_remote=108.,ts=int(f.ts.iloc[i])+900000,expires_ts=int(f.ts.iloc[i])+3600000,
           zone_id='z',meta={'nested':{'x':[1]},'regime':'range'})
    d.update(kw)
    return NS(**d)


def extract(f, scan, filters=(), p=None):
    return extract_legacy_main_candidates(bars(f),NS(atr=np.ones(len(f))),p or params(),list(filters),
             normalized_frame=f,warmup_bars=0,scan_fn=scan)


class MappingTests(unittest.TestCase):
    def test_expiry_strict_gap_minus_one(self):
        f=frame(gap=True)
        ts=f.ts.to_numpy()
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[0]),-1)
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[2]+900000),2)
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[3]),2)
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[-1]+900000),len(f)-1)
        self.assertEqual(expiry_bar_for_timestamp(ts,ts[2]),1)

    def test_spread_normalize_once_and_order(self):
        f=frame()
        self.assertTrue(np.allclose(f.spread,.2))
        with self.assertRaises(ValueError):
            normalize_input_frame(f,source_spread_unit='price',point=.01,tf_ms=900000)
        with self.assertRaises(ValueError):
            normalize_input_frame(pd.DataFrame(dict(ts=[1704067200000,1704067200000],open=1.,high=2.,low=0.,close=1.,spread=1.)),source_spread_unit='points',point=.01,tf_ms=900000)
        with self.assertRaises(ValueError):
            expiry_bar_for_timestamp([3,2],3)

    def test_conservation_duplicate_veto_stopcap_unsupported_and_deepcopy(self):
        f=frame()
        originals=[signal(0,f),signal(0,f),signal(0,f,id='veto',entry=103.),
                   signal(0,f,id='wide',entry=104.,stop=102.),
                   signal(0,f,id='limit',entry=105.,stop=103.,entry_type='limit'),
                   signal(0,f,id='unknown',entry=106.,stop=104.,entry_type='unknown')]
        before=deepcopy([vars(x) for x in originals])
        class Mutate:
            def __call__(self,s,c,i):
                s.meta['nested']['x'].append(2)
                if s.id=='veto': return 'synthetic_veto'
                if s.id=='wide': s.stop=90.
        ledger,sigs=extract(f,lambda c,i: originals if i==0 else [],[Mutate()])
        self.assertEqual(len(ledger),6)
        self.assertEqual(ledger.status.tolist(),['pass','duplicate','veto','stopcap','unsupported','unsupported'])
        self.assertEqual(len(sigs),1)
        self.assertEqual(len(ledger),sum(int(ledger.status.eq(s).sum()) for s in TERMINAL_EXTRACTION))
        self.assertEqual(before,[vars(x) for x in originals])
        self.assertEqual(ledger.iloc[0].before['meta']['nested']['x'],[1])
        self.assertEqual(ledger.iloc[0].after['meta']['nested']['x'],[1,2])
        self.assertEqual(ledger.iloc[0].filter_trace[0]['before']['meta']['nested']['x'],[1])
        self.assertEqual(list(sigs),SIGNAL_COLUMNS)
        self.assertEqual(sigs.iloc[0].target,122.)
        self.assertEqual(sigs.iloc[0].bar,0)
        self.assertEqual(sigs.iloc[0].time,f.index[0])
        self.assertEqual(sigs.iloc[0].evidence['available_close'],int(f.ts.iloc[0])+900000)
        self.assertEqual(len(set(ledger.signal_id)),6)
        self.assertEqual(len(ledger_to_signals(ledger,group='raw')),4)
        again,_=extract(f,lambda c,i: originals if i==0 else [],[Mutate()])
        self.assertEqual(ledger.signal_id.tolist(),again.signal_id.tolist())

    def test_session_event_empty_and_unknown_time(self):
        f=frame()
        p=params()
        p.session.entry_start='09:00'
        l,s=extract(f,lambda c,i:[signal(i,f)],p=p)
        self.assertTrue(l.status.eq('session').all())
        self.assertTrue(s.empty)
        l,s=extract(f,lambda c,i:[])
        self.assertTrue(l.empty and s.empty)
        with self.assertRaises(ValueError):
            extract(f,lambda c,i:[signal(i,f,ts=int(f.ts.iloc[i]))])
        p=params()
        p.session.skip_events=['fake']
        l,s=extract_legacy_main_candidates(bars(f),NS(atr=np.ones(len(f))),p,[],normalized_frame=f,
            warmup_bars=0,scan_fn=lambda c,i:[signal(i,f)],event_gate=lambda *a:True)
        self.assertTrue(l.status.eq('event').all())

    def test_original_prefix_id_geometry_status(self):
        f=frame()
        scan=lambda c,i:[signal(i,f)]
        full,_=extract(f,scan)
        prefix,_=extract(f.iloc[:4].copy(),scan)
        cols=['signal_id','bar','entry','stop','target','status','status_reason']
        self.assertEqual(full.loc[full.bar<4,cols].to_dict('records'),prefix[cols].to_dict('records'))

    def test_common_executor_gap_bid_and_short_spread_once(self):
        from pa_engine.price_action.config import PAConfig
        f=frame(5)
        f.loc[f.index[1],['open','high','low','close']]=[104.,105.,103.,104.]
        l,s=extract(f,lambda c,i:[signal(i,f)] if i==0 else [])
        cfg=PAConfig()
        cfg=replace(cfg,execution=replace(cfg.execution,risk_cash=100.,point_value=100.,unit_step=.01,min_units=.01,max_units=10.,commission_per_unit=1.,slippage=.05))
        trades,done,summary=execute_common_fixed(f,s,cfg)
        self.assertEqual(done.iloc[0].status,'filled')
        self.assertEqual(done.iloc[0].fill_bar,1)
        self.assertAlmostEqual(trades.iloc[0].entry_price,104.25)
        # Short structural stop passes in bid units. Executor adds .2 exactly once.
        f=frame(4)
        f.loc[f.index[1],['open','high','low','close']]=[99.,100.,97.,99.]
        _,s=extract(f,lambda c,i:[signal(i,f,side=-1,entry=98.,stop=100.)] if i==0 else [])
        trades,done,summary=execute_common_fixed(f,s,cfg)
        self.assertAlmostEqual(trades.iloc[0].stop,100.2)
        self.assertEqual(trades.iloc[0].exit_reason,'fill_bar_stop')
        self.assertEqual(done.iloc[0].status,'filled')
        # Same-root evidence remains unchanged by wrapper/executor.
        self.assertNotIn('common_target_r',s.iloc[0].evidence)


if __name__=='__main__':
    unittest.main(verbosity=2)
