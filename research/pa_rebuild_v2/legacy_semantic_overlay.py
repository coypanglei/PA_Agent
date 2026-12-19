"""Research-only semantic overlay for the original v064 Engine/SimBroker.

Adds three experimental layers around the unchanged legacy engine:
- expected-fill reward space using spread/slippage and known structure obstacles;
- explicit entry-kind and target-basis labels so pullback/retest and breakout
  candidates are not conflated;
- close-time revalidation of unfilled pending orders against saved premise and
  latest known obstacles.

The production Engine, SimBroker, filters and v064 parameters are not modified.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from math import isfinite
import pandas as pd

ENTRY_KIND_BY_SETUP={
    'range_fade':'range_reversion_stop',
    'failed_breakout':'failed_breakout_reclaim_stop',
    'trend_pullback':'pullback_stop',
    'second_entry':'pullback_stop',
    'video_second_entry':'pullback_stop',
    'video_second_entry_native':'pullback_stop',
    'breakout_retest':'breakout_retest_stop',
    'breakout_pullback':'breakout_retest_stop',
    'squeeze_breakout':'breakout_continuation_stop',
}

@dataclass(frozen=True)
class LegacySemanticConfig:
    gate_space: bool=True
    recheck_pending: bool=True
    recheck_space: bool=True
    min_space_atr: float=.5
    point: float=.01
    def __post_init__(self):
        if isinstance(self.min_space_atr,bool) or not isfinite(self.min_space_atr) or self.min_space_atr<0:
            raise ValueError('min_space_atr must be finite and nonnegative')
        if isinstance(self.point,bool) or not isfinite(self.point) or self.point<=0:
            raise ValueError('point must be positive')
        for name in ('gate_space','recheck_pending','recheck_space'):
            if type(getattr(self,name)) is not bool:
                raise ValueError(name+' must be bool')


def _row_dict(row):
    return row if isinstance(row,dict) else row.to_dict()


def _spread_slip(ctx,i):
    p=ctx.p
    bar_spread=float(ctx.bars.spread[i]) if i<len(ctx.bars.spread) else 0.
    spread=bar_spread if bar_spread>0 else float(p.costs.default_spread)
    spread+=float(p.costs.spread_add)
    atr=float(ctx.f.atr[i]) if i<len(ctx.f.atr) else 0.
    slip=float(p.costs.slippage_atr)*atr if isfinite(atr) and atr>0 else 0.
    return spread,slip


def expected_fill_quote(sig,ctx,i):
    """Expected fill in the legacy market-coordinate conventions.

    Long stop/market entries pay ask (entry + spread) plus adverse slippage;
    short entries receive bid minus slippage. Limit orders are assumed to fill
    at their order level without extra slippage for this conservative,
    signal-close comparison. Gaps are left to the actual SimBroker.
    """
    side=int(sig.side);entry=float(sig.entry)
    spread,slip=_spread_slip(ctx,i)
    et=str(getattr(sig,'entry_type','stop'))
    if side==1:
        fill=entry+(spread if et in ('stop','market') else 0.)+(slip if et in ('stop','market') else 0.)
    else:
        fill=entry-(slip if et in ('stop','market') else 0.)
    return fill,spread,slip


def _known_obstacles(row,side,fill,spread,i):
    ev=row.get('evidence')
    ev=ev if isinstance(ev,dict) else {}
    out=[]
    rb=ev.get('range_bounds')
    if rb is not None:
        try: lo,hi=float(rb[0]),float(rb[1])
        except (TypeError,ValueError,IndexError): lo=hi=None
        if lo is not None and all(isfinite(x) for x in (lo,hi)):
            q=hi if side==1 else lo
            if side*(q-fill)>0: out.append((q,'range_bound'))
    key='last_slow_high' if side==1 else 'last_slow_low'
    pivot=ev.get(key)
    if isinstance(pivot,dict):
        confirmed=pivot.get('confirmed_bar')
        if confirmed is not None and int(confirmed)<=int(i):
            try: q=float(pivot.get('price'))
            except (TypeError,ValueError): q=None
            if q is not None and isfinite(q) and side*(q-fill)>0:
                out.append((q,'confirmed_slow_pivot'))
    return out


def space_assessment(sig,ctx,i,row,config):
    """Expected-fill reward space in bid-equivalent target coordinates.

    For longs the paid fill is ask and target is bid. For shorts the received
    fill is bid and target is ask; subtracting spread converts the target to
    bid-equivalent so the same distance formula applies on both sides.
    """
    fill,spread,slip=expected_fill_quote(sig,ctx,i)
    side=int(sig.side)
    atr=float(ctx.f.atr[i]) if i<len(ctx.f.atr) else 0.
    old_target=getattr(sig,'tp_remote',None)
    if old_target is None or not isfinite(float(old_target)):
        return dict(fill_quote=fill,spread=spread,slippage=slip,effective_target=None,space=None,
                    required=None,obstacles=[],chosen_obstacle=None,target_basis='unavailable',
                    reason='pa_target_unavailable',legacy_target=old_target,atr=atr)
    old_target=float(old_target)
    legacy_space_target=old_target if side==1 else old_target-spread
    obstacles=_known_obstacles(row,side,fill,spread,i)
    candidates=[(legacy_space_target,'legacy_R_target')]+[(q,src) for q,src in obstacles]
    chosen=min(candidates,key=lambda z:z[0]) if side==1 else max(candidates,key=lambda z:z[0])
    target=chosen[0]
    space=side*(target-fill)
    required=max(float(config.min_space_atr)*atr,spread+2*float(config.point))
    reason='pa_expected_fill_space_insufficient' if space<required else None
    return dict(fill_quote=fill,spread=spread,slippage=slip,effective_target=target,space=space,
                required=required,obstacles=obstacles,chosen_obstacle=chosen[1],
                target_basis=('known_structure_obstacle' if chosen[1]!='legacy_R_target' else 'legacy_R_target'),
                reason=reason,legacy_target=old_target,atr=atr)


def _premise(sig,ctx,i):
    side=int(sig.side);setup=str(getattr(sig,'setup',''))
    base=None;source=None
    zones=ctx.zones(i) if hasattr(ctx,'zones') else []
    zone=next((z for z in zones if getattr(z,'id',None)==getattr(sig,'zone_id',None)),None)
    if setup in ('range_fade','failed_breakout') and zone is not None:
        base=float(zone.low if side==1 else zone.high);source=setup+'_zone_edge'
    elif setup=='breakout_retest' and zone is not None:
        base=float(zone.high if side==1 else zone.low);source='breakout_retest_level'
    elif setup=='trend_pullback':
        try:
            v=float(ctx.f.h_pullback_low[i] if side==1 else ctx.f.l_pullback_high[i])
            if isfinite(v): base=v;source='pullback_extreme'
        except (AttributeError,IndexError,TypeError): pass
    return base,source


class LegacySemanticFilter:
    """Research-only post-legacy-filter layer; does not alter setup scan rules."""
    def __init__(self,observations,config=None):
        if not isinstance(observations,pd.DataFrame) or not observations.index.is_unique or not observations.index.is_monotonic_increasing:
            raise ValueError('aligned unique increasing observations required')
        self.observations=observations
        self.config=LegacySemanticConfig() if config is None else config
        self.ledger=[]
    def __call__(self,sig,ctx,i):
        row=_row_dict(self.observations.iloc[i])
        kind=ENTRY_KIND_BY_SETUP.get(str(getattr(sig,'setup','')),'other_stop')
        assessment=space_assessment(sig,ctx,i,row,self.config)
        premise,premise_source=_premise(sig,ctx,i)
        sig.meta['pa_semantic']={
            'version':'legacy_pa_semantic_v1','entry_kind':kind,'target_basis':assessment['target_basis'],
            'expected_fill_quote':assessment['fill_quote'],'space_effective_target':assessment['effective_target'],
            'space':assessment['space'],'required_space':assessment['required'],'chosen_obstacle':assessment['chosen_obstacle'],
            'premise_break_level':premise,'premise_source':premise_source,
            'available_bar':int(i),'setup':str(getattr(sig,'setup','')),
        }
        reason=assessment['reason'] if self.config.gate_space else None
        self.ledger.append(dict(
            mode='entry',signal_id=str(sig.id),setup=str(getattr(sig,'setup','')),side=int(sig.side),
            entry_kind=kind,target_basis=assessment['target_basis'],time=str(self.observations.index[i]),
            bar=int(i),reason=reason or ('eligible' if self.config.gate_space else 'metadata_only'),
            entry=float(sig.entry),stop=float(sig.stop),tp1=float(sig.tp1),tp_remote=float(sig.tp_remote),
            expected_fill_quote=assessment['fill_quote'],effective_target=assessment['effective_target'],
            space=assessment['space'],required_space=assessment['required'],chosen_obstacle=assessment['chosen_obstacle'],
            premise_break_level=premise,premise_source=premise_source,
            observations=[{'price':q,'source':src} for q,src in assessment['obstacles']],
        ))
        return reason


def pending_semantic_recheck(sig,observations,ctx,i,close,config):
    meta=sig.meta.get('pa_semantic') if isinstance(getattr(sig,'meta',None),dict) else None
    if not isinstance(meta,dict): return None,None
    side=int(sig.side)
    level=meta.get('premise_break_level')
    if level is not None and isfinite(float(level)) and side*(close-float(level))<0:
        return dict(reason='pa_pending_premise_broken',premise_break_level=float(level),
                    premise_source=meta.get('premise_source'),close=close),'pa_pending_premise_broken'
    if config.recheck_space:
        row=_row_dict(observations.iloc[i])
        assessment=space_assessment(sig,ctx,i,row,config)
        if assessment.get('reason'):
            return dict(reason='pa_pending_space_failed',space=assessment.get('space'),
                        required_space=assessment.get('required'),chosen_obstacle=assessment.get('chosen_obstacle'),
                        expected_fill_quote=assessment.get('fill_quote'),effective_target=assessment.get('effective_target'),
                        close=close),'pa_pending_space_failed'
    return None,None


@contextmanager
def semantic_engine_hooks(observations,config,ledger):
    """Patch on_bar_close in-process for pending-order recheck, then restore."""
    import pa_engine.engine.core as core
    from pa_engine.setups.base import Ctx
    orig_close=core.Engine.on_bar_close
    def wrapped_on_bar_close(self,bars,f,i):
        close_ts=int(bars.ts[i])+bars.tf_ms
        close=float(bars.close[i])
        if config.recheck_pending:
            ctx=Ctx(bars=bars,f=f,p=self.p)
            for sig in list(self.broker.pending()):
                if int(getattr(sig,'ts',close_ts))>=close_ts: continue
                detail,reason=pending_semantic_recheck(sig,observations,ctx,i,close,config)
                if reason:
                    self.broker.cancel(sig.id,reason)
                    ledger.append({'mode':'pending_cancel','signal_id':str(sig.id),'setup':str(getattr(sig,'setup','')),
                                   'side':int(sig.side),'bar':int(i),'time':str(observations.index[i]),
                                   'reason':reason,'detail':detail})
        return orig_close(self,bars,f,i)
    core.Engine.on_bar_close=wrapped_on_bar_close
    try:
        yield
    finally:
        core.Engine.on_bar_close=orig_close
