"""Research-only PA permission overlay for unchanged legacy deterministic strategy.
This is a close-time veto after the legacy six-filter chain. It never rewrites
legacy entry/stop/target geometry and never reads future bars.
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd
from pa_engine.price_action.context import ContextConfig, build_context as _build_context
from pa_engine.price_action.structural import annotate_structure as _slow_observer
from pa_engine.price_action.structural_fast import annotate_structure_fast as _fast_observer

def spread_points_to_capped_price(values, *, point=0.01, cap=0.10):
    if not np.isfinite(point) or point <= 0 or not np.isfinite(cap) or cap <= 0:
        raise ValueError('point and cap must be finite and positive')
    raw=np.asarray(values,dtype=float)
    converted=np.where(np.isfinite(raw)&(raw>0),raw*point,cap)
    return np.where(converted>0,np.minimum(converted,cap),cap)

def build_context(frame, config):
    _module=__import__('pa_engine.price_action.context',fromlist=['context'])
    old=_module.annotate_structure
    _module.annotate_structure=_fast_observer
    try: return _build_context(frame,config)
    finally: _module.annotate_structure=old

@dataclass(frozen=True)
class LegacyPAConfig:
    context: ContextConfig = ContextConfig()
    allow_neutral: bool = True
    allow_narrow_with: bool = True
    allow_broad_with: bool = True
    allow_range_fades: bool = True

class LegacyPAPermissionFilter:
    """Veto only when a confirmed slow protected structure conflicts with setup."""
    def __init__(self, observations, config=None):
        self.observations = observations
        self.config = LegacyPAConfig() if config is None else config
        self.veto_ledger = []
        if (not isinstance(observations, pd.DataFrame) or not observations.index.is_unique
                or not observations.index.is_monotonic_increasing):
            raise ValueError('aligned, unique, increasing PA observations required')
    def __call__(self, sig, ctx, i):
        row = self.observations.iloc[i]
        side, direction, phase = int(sig.side), int(row.direction), str(row.background)
        if direction == 0:
            return None if self.config.allow_neutral else 'pa_neutral_unpermissioned'
        if phase == 'range':
            return None if self.config.allow_range_fades else 'pa_range_disabled'
        evidence = row.get('evidence', {})
        if not isinstance(evidence, dict): evidence = {}
        sig.meta['pa_overlay'] = {
            'available_bar': int(i), 'available_time': str(row.name),
            'phase': phase, 'direction_permission': direction,
            'slow_direction': int(evidence.get('slow_direction', 0)),
            'protection_confirmed_bar': evidence.get('protection_confirmed_bar'),
            'anchor_source': evidence.get('anchor_source'),
            'rule_version': 'legacy_pa_permission_v1'
        }
        if side != direction:
            sig.meta['pa_overlay']['veto_reason'] = 'pa_against_protected_structure'
            self.veto_ledger.append({
                'signal_id': str(sig.id), 'setup': str(sig.setup), 'side': side,
                'signal_time': str(row.name), 'available_bar': int(i),
                'phase': phase, 'direction_permission': direction,
                'slow_direction': int(evidence.get('slow_direction', 0)),
                'protection_confirmed_bar': evidence.get('protection_confirmed_bar'),
                'anchor_source': evidence.get('anchor_source'),
                'reason': 'pa_against_protected_structure',
                'rule_version': 'legacy_pa_permission_v1'})
            return 'pa_against_protected_structure'
        if phase == 'narrow_channel' and not self.config.allow_narrow_with:
            return 'pa_narrow_channel_disabled'
        if phase == 'broad_channel' and not self.config.allow_broad_with:
            return 'pa_broad_channel_disabled'
        if phase not in ('breakout','narrow_channel','broad_channel','range','transition'):
            raise ValueError('unknown PA phase: '+phase)
        return None

def build_legacy_pa_filter(frame, config=None):
    cfg = LegacyPAConfig() if config is None else config
    observations = build_context(frame, cfg.context)
    if not observations.index.equals(frame.index):
        raise ValueError('PA context index mismatch')
    return LegacyPAPermissionFilter(observations, cfg), observations

class PAOpportunityFilter:
    """Independent PA rule-family experiments; one mode per backtest, no tuning."""
    MODES={'direction_permission','structure_target','space_gate','phase_risk','range_midpoint_target'}
    RISK={'breakout':1.0,'narrow_channel':0.8,'broad_channel':0.6,'range':0.4,'transition':0.5}
    def __init__(self, observations, mode, *, min_space_atr=.5, point=.01):
        if mode not in self.MODES: raise ValueError('unknown PA mode')
        if not isinstance(observations,pd.DataFrame) or not observations.index.is_monotonic_increasing or not observations.index.is_unique:
            raise ValueError('aligned increasing PA observations required')
        self.observations=observations;self.mode=mode;self.min_space_atr=float(min_space_atr);self.point=float(point);self.ledger=[]
    def __call__(self,sig,ctx,i):
        row=self.observations.iloc[i];ev=row.get('evidence',{});ev=ev if isinstance(ev,dict) else {}
        phase=str(row.background);side=int(sig.side);direction=int(row.direction)
        if self.mode=='direction_permission':
            return self._direction_gate(sig,row,i,phase,side,direction,ev)
        entry=float(sig.entry);stop=float(sig.stop);risk=abs(entry-stop)
        target=getattr(sig,'tp_remote',None);target_before=target;reason=None;chosen=None
        if self.mode=='range_midpoint_target':
            rb=ev.get('range_bounds')
            if phase=='range' and rb is not None and len(rb)==2:
                midpoint=(float(rb[0])+float(rb[1]))/2.
                first_target=getattr(sig,'tp1',None)
                beyond_first=first_target is None or side*(midpoint-float(first_target))>=0
                before_remote=target is None or side*(midpoint-float(target))<0
                if side*(midpoint-entry)>0 and beyond_first and before_remote:
                    target=midpoint;chosen='known_range_midpoint';sig.tp_remote=target
                    sig.meta['pa_rule_family']={'mode':self.mode,'available_bar':i,'phase':phase,'known_range_bounds':tuple(float(v) for v in rb),'known_midpoint':midpoint,'target_before':target_before,'target_after':target,'first_target':first_target,'target_order_preserved':True}
        elif self.mode=='structure_target':
            atr=float(ctx.f.atr[i])
            if not atr>0 or not risk>0: return 'pa_invalid_geometry'
            candidates=[]
            rb=ev.get('range_bounds')
            if rb is not None:
                q=float(rb[1] if side==1 else rb[0])
                if side*(q-entry)>0: candidates.append((q,'known_range_boundary'))
            key='last_slow_high' if side==1 else 'last_slow_low'
            pivot=ev.get(key)
            if isinstance(pivot,dict) and pivot.get('confirmed_bar',i+1)<=i:
                q=float(pivot['price'])
                if side*(q-entry)>0: candidates.append((q,pivot.get('event_id','confirmed_slow_pivot')))
            if candidates:
                obstacle,source=min(candidates,key=lambda z:side*(z[0]-entry))
                first_target=getattr(sig,'tp1',None)
                beyond_first=first_target is None or side*(obstacle-float(first_target))>=0
                before_remote=target is None or side*(obstacle-float(target))<0
                if beyond_first and before_remote:
                    target=float(obstacle);chosen=source
                    sig.tp_remote=target
                    sig.meta['pa_rule_family']={'mode':self.mode,'available_bar':i,'phase':phase,'known_obstacle':obstacle,'obstacle_source':source,'target_before':target_before,'target_after':target,'first_target':first_target,'target_order_preserved':True}
        elif self.mode=='space_gate':
            atr=float(ctx.f.atr[i])
            if not atr>0 or not risk>0: return 'pa_invalid_geometry'
            spread=float(ctx.bars.spread[i]);spread=spread if spread>0 else .1
            paid_entry=entry+(spread if side==1 else 0)
            known=[]
            rb=ev.get('range_bounds')
            if rb is not None: known.append(float(rb[1] if side==1 else rb[0]))
            key='last_slow_high' if side==1 else 'last_slow_low';pivot=ev.get(key)
            if isinstance(pivot,dict) and pivot.get('confirmed_bar',i+1)<=i: known.append(float(pivot['price']))
            obs=[x for x in known if side*(x-paid_entry)>0]
            nearest=min(obs,key=lambda x:side*(x-paid_entry)) if obs else None
            space=None if nearest is None else side*(nearest-paid_entry)
            required=max(self.min_space_atr*atr, spread+2*self.point)
            if nearest is not None and space < required:
                reason='pa_insufficient_known_space'
                sig.meta['pa_rule_family']={'mode':self.mode,'available_bar':i,'phase':phase,'nearest_obstacle':nearest,'gross_space':space,'required_space':required}
        elif self.mode=='phase_risk':
            mult=self.RISK.get(phase,.5)
            prior=float(sig.meta.get('floor_risk_mult',1.0) or 1.0)
            sig.meta['floor_risk_mult']=prior*mult
            sig.meta['pa_rule_family']={'mode':self.mode,'available_bar':i,'phase':phase,'pa_risk_factor':mult,'legacy_floor_factor_before':prior,'combined_floor_factor':prior*mult}
        evidence=dict(sig.meta.get('pa_rule_family',{}))
        rowlog={'signal_id':str(sig.id),'setup':str(sig.setup),'side':side,'time':str(row.name),'bar':i,'phase':phase,'mode':self.mode,'reason':reason or ('modified' if chosen is not None else 'eligible'),'chosen_structure':chosen,'decision_evidence':evidence}
        self.ledger.append(rowlog)
        return reason
