"""Run with python -I path/to/selftest_structural.py. No package imports."""
import importlib.util
import pathlib
import sys
from dataclasses import replace
import numpy as np
import pandas as pd

p=pathlib.Path(__file__).with_name('structural.py')
spec=importlib.util.spec_from_file_location('structural_under_test',p)
s=importlib.util.module_from_spec(spec);sys.modules[spec.name]=s;spec.loader.exec_module(s)

def frame(values):
    values=np.asarray(values,dtype=float)
    opens=np.r_[values[0],values[:-1]]
    return pd.DataFrame(dict(open=opens,high=np.maximum(opens,values)+.05,low=np.minimum(opens,values)-.05,close=values),index=pd.date_range('2025-01-01',periods=len(values),freq='h'))

def events(out,kind=None):
    return [e for row in out.events for e in row if kind is None or e['kind']==kind]


def main():
    cfg=s.StructuralConfig(atr_period=2,reversal_atr=.5,min_pivot_bars=1,break_atr=.05,test_tolerance_atr=.3,strong_body=.5,strong_close=.7)
    data=frame([10,10,11,12,12,11,10,10,11,12,13,14,14,13,12,12,13,14,15,15,14,13,11,10,11,13,14.8,14.8,13,11,10,9,8])
    full=s.annotate_structure(data,cfg)
    for n in range(1,len(data)+1):
        prefix=s.annotate_structure(data.iloc[:n],cfg)
        pd.testing.assert_frame_equal(prefix,full.iloc[:n])
    perturbed=data.copy();perturbed.iloc[20:]=frame([70]*13).to_numpy()
    pd.testing.assert_frame_equal(s.annotate_structure(perturbed,cfg).iloc[:20],full.iloc[:20])
    pivots=events(full,'pivot_confirmed')
    assert len(pivots)>=4
    assert all(a['side']==-b['side'] for a,b in zip(pivots,pivots[1:]))
    assert all(e['pivot_bar']<e['confirmed_bar'] for e in pivots)
    by_id={e['event_id']:e for e in events(full)}
    for e in events(full,'pivot_protected'):
        assert all(by_id[j]['confirmed_bar']<e['confirmed_bar'] for j in e['source_event_ids'])
    assert events(full,'mtr_candidate_confirmed'), 'MTR positive case required'
    for e in events(full,'mtr_candidate_confirmed'):
        assert e['break_bar']<e['test_bar']<e['opposite_bar']<e['confirmed_bar']
    # Old-trend acceptance invalidates before test/follow can occur.
    invalid=frame(list(data.close.iloc[:23])+[17,18,19])
    invalid_out=s.annotate_structure(invalid,cfg)
    assert events(invalid_out,'mtr_invalidated') and not events(invalid_out,'mtr_candidate_confirmed')
    expired=s.annotate_structure(data,replace(cfg,mtr_expiry_bars=1))
    assert events(expired,'mtr_expired') and not events(expired,'mtr_candidate_confirmed')
    # Explicit three-bar wick microgap, then partial and complete fill.
    gap=frame([10,10,12,13,11,9])
    gout=s.annotate_structure(gap,cfg)
    assert events(gout,'microgap_created') and events(gout,'gap_filled')
    for row in gout.active_gaps:
        assert all(0<g['remaining']<=g['upper']-g['lower'] for g in row)
    mirrored=data.copy()
    mirrored['open']=-data.open;mirrored['close']=-data.close
    mirrored['high']=-data.low;mirrored['low']=-data.high
    mout=s.annotate_structure(mirrored,cfg)
    assert events(mout,'mtr_candidate_confirmed') and events(mout,'mtr_candidate_confirmed')[0]['side']==1
    flat=s.annotate_structure(frame([10]*15),cfg)
    assert not events(flat,'pivot_confirmed') and not events(flat,'mtr_candidate_confirmed')
    mono=s.annotate_structure(frame(range(10,40)),cfg)
    assert not events(mono,'pivot_confirmed') and not events(mono,'mtr_candidate_confirmed')
    for bad in (dict(reversal_atr='1'),dict(min_pivot_bars=True),dict(strong_close=.4)):
        try:s.StructuralConfig(**bad)
        except ValueError:pass
        else:raise AssertionError(bad)
    assert s.annotate_structure(data.iloc[:0],cfg).empty
    print('PASS all-prefix/suffix, alternating pivots, confirmation lag, protection delay, stage order, flat/equal/one-way, validation, empty')
    print([(e['kind'],e['confirmed_bar']) for e in events(full) if e['kind'] not in ('microgap_created','gap_partially_filled','gap_filled')])

if __name__=='__main__':main()
