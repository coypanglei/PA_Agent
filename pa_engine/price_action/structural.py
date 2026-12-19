"""Causal structural research annotations, deliberately disconnected from run().

Research definitions, not a verified reproduction of the PA videos. One output row
per CLOSED input bar. events only contain facts becoming available on that row.
Pivot markers retain pivot_bar and confirmed_bar, never backfilled at pivot_bar.
MTR is observation-only and requires strictly later stages. No orders are produced.
Microgap means a three-bar wick non-overlap, not an overnight opening gap.
"""
from dataclasses import dataclass, fields
from math import isfinite
import numpy as np
import pandas as pd


@dataclass(frozen=True)
class StructuralConfig:
    atr_period: int = 14
    reversal_atr: float = 1.0
    min_pivot_bars: int = 2
    break_atr: float = 0.10
    gap_min_atr: float = 0.05
    gap_lifetime_bars: int = 80
    test_tolerance_atr: float = 0.50
    mtr_expiry_bars: int = 40
    strong_body: float = 0.60
    strong_close: float = 0.75
    def __post_init__(self):
        for f in fields(self):
            v=getattr(self,f.name)
            if not isinstance(v,(int,float)) or isinstance(v,bool) or not isfinite(v) or v<=0:
                raise ValueError(f'{f.name} must be numeric, finite and positive')
        for name in ('atr_period','min_pivot_bars','gap_lifetime_bars','mtr_expiry_bars'):
            if type(getattr(self,name)) is not int:
                raise ValueError(f'{name} must be int')
        if self.atr_period<2 or self.strong_body>=1 or not .5<self.strong_close<1:
            raise ValueError('invalid ATR period or strong-bar thresholds')


COLUMNS=['bar','time','atr','trend','last_pivot','protected','mtr_phase','active_gaps','events']


def annotate_structure(frame, config=None):
    """Return closed-bar snapshots with immutable-by-convention event dictionaries.

    trend is 0/1/-1. Pivot side 1 means high, -1 low. protected side is the
    direction it protects. ATR and pivot reversal thresholds freeze on candidate
    creation, so later volatility cannot retrospectively move a confirmation.
    Initial direction uses close displacement from the first ATR-ready close.
    No secondary wedge/triangle/final-flag labels are emitted by this first layer.
    """
    c=StructuralConfig() if config is None else config
    if not isinstance(c,StructuralConfig): raise ValueError('config must be StructuralConfig')
    if not isinstance(frame,pd.DataFrame) or not isinstance(frame.index,pd.DatetimeIndex):
        raise ValueError('frame requires DatetimeIndex')
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing or frame.index.hasnans:
        raise ValueError('index must be unique increasing and non-null')
    names=['open','high','low','close']
    if not frame.columns.is_unique or any(n not in frame for n in names): raise ValueError('unique OHLC required')
    f=frame[names].astype(float)
    if not np.isfinite(f.to_numpy()).all(): raise ValueError('finite OHLC required')
    if ((f.high<f[['open','low','close']].max(axis=1)) | (f.low>f[['open','high','close']].min(axis=1))).any():
        raise ValueError('invalid OHLC')
    tr=pd.concat([f.high-f.low,(f.high-f.close.shift()).abs(),(f.low-f.close.shift()).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/c.atr_period,adjust=False,min_periods=c.atr_period).mean()
    rows=[];serial=0;trend=0;direction=0;seed=None;candidate=None
    pivots=[];protected=None;mtr=None;gaps=[];used_protection=set()
    def event(kind,i,side=0,**kwargs):
        nonlocal serial
        serial+=1
        return dict(event_id=serial,kind=kind,rule_id='STRUCT.'+kind.upper(),confirmed_bar=i,available_bar=i,side=side,**kwargs)
    def is_strong(r,s):
        w=r.high-r.low
        return w>0 and abs(r.close-r.open)/w>=c.strong_body and s*(r.close-r.open)>0 and ((r.close-r.low)/w>=c.strong_close if s==1 else (r.close-r.low)/w<=1-c.strong_close)
    for i,(time,r) in enumerate(f.iterrows()):
        ev=[];a=float(atr.iloc[i]);ready=isfinite(a) and a>0
        # Existing gaps are updated before this bar can create another gap.
        for g in list(gaps):
            if i-g['created_bar']>c.gap_lifetime_bars:
                ev.append(event('gap_expired',i,g['side'],source_event_ids=(g['event_id'],)))
                gaps.remove(g);continue
            depth=max(0.,g['upper']-r.low) if g['side']==1 else max(0.,r.high-g['lower'])
            remaining=min(g['remaining'],max(0.,(g['upper']-g['lower'])-depth))
            if remaining<g['remaining']:
                g['remaining']=remaining
                ev.append(event('gap_filled' if remaining==0 else 'gap_partially_filled',i,g['side'],source_event_ids=(g['event_id'],),remaining=remaining))
            if remaining==0: gaps.remove(g)
        if ready:
            # Every MTR stage sees only the prior stage as of bar start.
            if mtr is not None:
                s=mtr['old_direction'];phase=mtr['phase']
                if i-mtr['break_bar']>c.mtr_expiry_bars:
                    ev.append(event('mtr_expired',i,-s,source_event_ids=(mtr['break_event'],)))
                    mtr=None
                elif s*(r.close-mtr['extreme'])>c.test_tolerance_atr*mtr['atr']:
                    ev.append(event('mtr_invalidated',i,-s,source_event_ids=(mtr['break_event'],),reason='original_trend_accepted_beyond_extreme'))
                    mtr=None
                elif phase=='broken' and i>mtr['break_bar']:
                    mtr['reaction']=min(mtr['reaction'],r.low) if s==1 else max(mtr['reaction'],r.high)
                    reached=r.high>=mtr['extreme']-c.test_tolerance_atr*mtr['atr'] if s==1 else r.low<=mtr['extreme']+c.test_tolerance_atr*mtr['atr']
                    reactions=[p for p in pivots if p['side']==-s and p['pivot_bar']>mtr['break_bar'] and p['confirmed_bar']<i]
                    if reached and reactions:
                        reaction=reactions[-1]
                        e=event('mtr_extreme_test',i,-s,source_event_ids=(mtr['break_event'],reaction['event_id']),pivot_bar=mtr['extreme_bar'],extreme=mtr['extreme'])
                        ev.append(e);mtr.update(phase='tested',test_bar=i,test_event=e['event_id'],test_trigger=reaction['price'])
                elif phase=='tested' and i>mtr['test_bar']:
                    if -s*(r.close-mtr['test_trigger'])>c.break_atr*mtr['atr'] and is_strong(r,-s):
                        e=event('mtr_opposite_break',i,-s,source_event_ids=(mtr['test_event'],),level=mtr['test_trigger'])
                        ev.append(e);mtr.update(phase='opposite_break',opposite_bar=i,opposite_close=float(r.close),opposite_event=e['event_id'])
                elif phase=='opposite_break' and i>mtr['opposite_bar']:
                    if -s*(r.close-mtr['opposite_close'])>0 and is_strong(r,-s):
                        ev.append(event('mtr_candidate_confirmed',i,-s,source_event_ids=(mtr['break_event'],mtr['test_event'],mtr['opposite_event']),break_bar=mtr['break_bar'],test_bar=mtr['test_bar'],opposite_bar=mtr['opposite_bar']))
                        mtr=None
            # Protection must have existed before the current structural break.
            if protected and i>protected['effective_bar'] and protected['side']*(r.close-protected['price']) < -c.break_atr*protected['atr']:
                old=protected['side'];e=event('protected_structure_break',i,-old,source_event_ids=(protected['event_id'],),pivot_bar=protected['pivot_bar'],level=protected['price'])
                ev.append(e)
                old_extremes=[p for p in pivots if p['side']==old]
                if trend==old and old_extremes:
                    p=old_extremes[-1]
                    mtr=dict(phase='broken',old_direction=old,break_bar=i,break_event=e['event_id'],extreme=p['price'],extreme_bar=p['pivot_bar'],atr=a,reaction=float(r.low if old==1 else r.high))
                    ev.append(event('mtr_armed',i,-old,source_event_ids=(e['event_id'],p['event_id'])))
                trend=0;protected=None
            # A later close beyond a confirmed trend extreme protects its intervening opposite pivot.
            if len(pivots)>=2:
                opposite=pivots[-1];prior=pivots[-2];s=prior['side']
                if opposite['side']==-s and opposite['event_id'] not in used_protection and i>opposite['confirmed_bar'] and s*(r.close-prior['price'])>c.break_atr*opposite['atr']:
                    e=event('pivot_protected',i,s,source_event_ids=(prior['event_id'],opposite['event_id']),pivot_bar=opposite['pivot_bar'],price=opposite['price'])
                    ev.append(e);protected=dict(event_id=e['event_id'],side=s,pivot_bar=opposite['pivot_bar'],price=opposite['price'],atr=opposite['atr'],effective_bar=i)
                    used_protection.add(opposite['event_id']);trend=s
            # Bootstrap once, then use strict alternating directional-change pivots.
            if seed is None:
                seed=dict(price=float(r.close),atr=a,bar=i)
            if direction==0 and abs(r.close-seed['price'])>=c.reversal_atr*seed['atr']:
                direction=1 if r.close>seed['price'] else -1
                candidate=dict(price=float(r.high if direction==1 else r.low),bar=i,atr=a)
                ev.append(event('initial_direction',i,direction,source_event_ids=()))
            elif direction and candidate:
                extends=r.high>candidate['price'] if direction==1 else r.low<candidate['price']
                if extends:
                    candidate=dict(price=float(r.high if direction==1 else r.low),bar=i,atr=a)
                reversal=direction*(candidate['price']-r.close)>=c.reversal_atr*candidate['atr']
                if not extends and i-candidate['bar']>=c.min_pivot_bars and reversal:
                    e=event('pivot_confirmed',i,direction,pivot_bar=candidate['bar'],price=candidate['price'],atr=candidate['atr'],source_event_ids=())
                    ev.append(e)
                    if pivots:
                        prev=pivots[-1]
                        ev.append(event('leg_confirmed',i,direction,source_event_ids=(prev['event_id'],e['event_id']),start_bar=prev['pivot_bar'],end_bar=e['pivot_bar'],distance=abs(e['price']-prev['price'])))
                    pivots.append(e);direction=-direction
                    candidate=dict(price=float(r.high if direction==1 else r.low),bar=i,atr=a)
            if i>=2:
                old=f.iloc[i-2]
                s=1 if r.low-old.high>=c.gap_min_atr*a else -1 if old.low-r.high>=c.gap_min_atr*a else 0
                if s:
                    lower,upper=(float(old.high),float(r.low)) if s==1 else (float(r.high),float(old.low))
                    e=event('microgap_created',i,s,source_event_ids=(),start_bar=i-2,lower=lower,upper=upper)
                    ev.append(e);gaps.append(dict(event_id=e['event_id'],created_bar=i,side=s,lower=lower,upper=upper,remaining=upper-lower))
        rows.append(dict(bar=i,time=time,atr=a,trend=trend,last_pivot=None if not pivots else dict(pivots[-1]),protected=None if protected is None else dict(protected),mtr_phase='none' if mtr is None else mtr['phase'],active_gaps=tuple(dict(g) for g in gaps),events=tuple(ev)))
    return pd.DataFrame(rows,columns=COLUMNS,index=frame.index)
