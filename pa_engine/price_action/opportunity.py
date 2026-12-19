"""Prospective reward-space audit. Does not submit or cancel orders.

Uses only the signal-close management row. Keeps its decision separate from the
resting-order fill model, where an already-triggered gap cannot be rejected.
"""
from dataclasses import dataclass
from math import isfinite
from copy import deepcopy
import pandas as pd

@dataclass(frozen=True)
class OpportunityConfig:
    min_net_reward_risk: float = .5
    min_average_bar_space: float = 1.
    average_bar_period: int = 20
    def __post_init__(self):
        for name in ("min_net_reward_risk","min_average_bar_space"):
            value=getattr(self,name)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not isfinite(value) or value<0:
                raise ValueError(name+" must be finite and nonnegative")
        if type(self.average_bar_period) is not int or self.average_bar_period<1:
            raise ValueError("average_bar_period must be a positive integer")

def audit_opportunities(features,signals,management_plan,execution_config,config=None):
    """Return one row per supplied signal, retaining every rejection explanation.

    Existing target and signal-close obstacle are compared in BID coordinates.
    Long paid entry includes signal-close spread/slippage, shorts cover at ask.
    Two-sided commission and stop slippage are charged to planned risk. No future
    adverse excursion, trigger-bar quotes or post-entry management rows are read.
    Unknown obstacle/average range remains unknown, never automatically passed.
    The space gate is measured from the cost-adjusted expected fill (planned_entry),
    not the raw resting-order price; gross_target_space is retained only for audit
    comparison. entry_kind and target_basis are carried in signal evidence and
    surfaced in each audit row so retest/pullback and breakout-style candidates are
    not conflated.
    """
    c=OpportunityConfig() if config is None else config
    if not isinstance(c,OpportunityConfig):raise ValueError("config must be OpportunityConfig")
    if not management_plan.index.equals(features.index):raise ValueError("plan index must align")
    mean_range=(features.high-features.low).rolling(c.average_bar_period,min_periods=c.average_bar_period).mean()
    rows=[];ex=execution_config
    for q in signals.itertuples():
        if isinstance(q.bar,bool) or isinstance(q.side,bool):raise ValueError("invalid signal bar/side")
        i=int(q.bar);side=int(q.side)
        if q.bar!=i or q.side!=side or not 0<=i<len(features) or side not in (-1,1):raise ValueError("invalid signal bar/side")
        p=management_plan.iloc[i]
        if isinstance(p.available_bar,bool) or isinstance(p.effective_bar,bool) or p.available_bar!=i or p.effective_bar!=i+1:raise ValueError("invalid plan clock")
        instruction=p.instructions.get(side,{})
        r=features.iloc[i];raw_spread=r.get("spread",ex.spread)
        if isinstance(raw_spread,bool):raise ValueError("invalid price/spread")
        spread=float(raw_spread)
        vals=(q.entry,q.stop,q.target,spread)
        if any(isinstance(v,bool) for v in vals) or not all(isfinite(float(v)) for v in vals) or spread<0:raise ValueError("invalid price/spread")
        obstacle=instruction.get("target")
        if obstacle is not None and (isinstance(obstacle,bool) or not isfinite(float(obstacle))):raise ValueError("obstacle must be finite or None")
        target=float(q.target)
        if obstacle is not None and side*(float(obstacle)-target)<0:target=float(obstacle)
        entry=float(q.entry)+(spread if side==1 else 0)+side*ex.slippage
        stop=float(q.stop)+(spread if side==-1 else 0)-side*ex.slippage
        exit_target=target+(spread if side==-1 else 0)-side*ex.slippage
        risk=side*(entry-stop)*ex.point_value+2*ex.commission_per_unit
        reward=side*(exit_target-entry)*ex.point_value-2*ex.commission_per_unit
        ratio=reward/risk if risk>0 else None
        average=float(mean_range.iloc[i])
        raw_space=side*(target-float(q.entry))
        # Space is what remains from the expected (cost-adjusted) fill, not from
        # the raw resting-order level. Subtracting entry slippage is conservative;
        # exit slippage is already reflected in the effective target. Unknown
        # obstacles remain unknown and cannot be passed by a large raw R target.
        planned_fill_space=side*(exit_target-entry)
        ev=getattr(q,"evidence",None)
        ev=ev if isinstance(ev,dict) else {}
        entry_kind=str(ev.get("entry_kind",getattr(q,"entry_kind","unspecified")) or "unspecified")
        target_basis=str(ev.get("target_basis",getattr(q,"target_basis","unspecified")) or "unspecified")
        reason="eligible"
        if risk<=0:reason="invalid_structural_risk"
        elif instruction.get("exit_next",False):reason="premise_already_failed"
        elif reward<=0:reason="obstacle_at_or_before_entry"
        elif ratio<c.min_net_reward_risk:reason="insufficient_net_reward_risk"
        elif not isfinite(average):reason="average_bar_space_unavailable"
        elif planned_fill_space<c.min_average_bar_space*average:reason="insufficient_average_bar_space"
        elif obstacle is None:reason="known_obstacle_unavailable"
        rows.append(dict(signal_id=int(q.signal_id),bar=i,time=features.index[i],side=side,eligible=reason=="eligible",reason=reason,planned_entry=entry,structural_stop=float(q.stop),remote_target=float(q.target),known_obstacle=obstacle,effective_target=target,planned_unit_risk=risk,planned_unit_reward=reward,net_reward_risk=ratio,average_bar_range=average,gross_target_space=raw_space,planned_fill_space=planned_fill_space,entry_kind=entry_kind,target_basis=target_basis,source_event_ids=deepcopy(tuple(instruction.get("target_event_ids",()))),available_bar=i,first_active_bar=i+1))
    columns=["signal_id","bar","time","side","eligible","reason","planned_entry","structural_stop","remote_target","known_obstacle","effective_target","planned_unit_risk","planned_unit_reward","net_reward_risk","average_bar_range","gross_target_space","planned_fill_space","entry_kind","target_basis","source_event_ids","available_bar","first_active_bar"]
    return pd.DataFrame(rows,columns=columns)
