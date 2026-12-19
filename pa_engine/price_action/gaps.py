"""E15 three-bar microgaps including equality, disconnected from trading.

The middle candle must be a directional trend candle. Its body threshold is an
explicit research choice. Equality is a valid zero-width support/resistance test,
kept active until a STRICT crossing of its boundary, not treated as filled at birth.
"""
from dataclasses import dataclass
from math import isfinite
import pandas as pd
from .features import build_features
from .config import FeatureConfig

@dataclass(frozen=True)
class GapConfig:
    middle_body_min: float = .5
    lifetime_bars: int = 80
    def __post_init__(self):
        if isinstance(self.middle_body_min,bool) or not isinstance(self.middle_body_min,(int,float)) or not isfinite(self.middle_body_min) or not 0<=self.middle_body_min<=1:
            raise ValueError("middle_body_min must be finite in [0,1]")
        if type(self.lifetime_bars) is not int or self.lifetime_bars<1:
            raise ValueError("lifetime_bars must be a positive integer")

def observe_microgaps(frame, config=None):
    c=GapConfig() if config is None else config
    if not isinstance(c,GapConfig):
        raise ValueError("config must be GapConfig")
    f=build_features(frame,FeatureConfig())
    active=[]; rows=[]; serial=0
    for i,r in enumerate(f.itertuples()):
        events=[]
        for g in list(active):
            breached=(r.low<g["lower"]) if g["side"]==1 else (r.high>g["upper"])
            if breached:
                events.append(dict(kind="microgap_breached",bar=i,source_id=g["id"]))
                active.remove(g)
            elif i-g["created_bar"]>c.lifetime_bars:
                events.append(dict(kind="microgap_expired",bar=i,source_id=g["id"]))
                active.remove(g)
            else:
                remaining=max(0.,min(g["remaining"],r.low-g["lower"] if g["side"]==1 else g["upper"]-r.high))
                if remaining<g["remaining"]:
                    g["remaining"]=remaining
                    events.append(dict(kind="microgap_boundary_test" if remaining==0 else "microgap_partial_fill",bar=i,source_id=g["id"],remaining=remaining))
        if i>=2:
            first=f.iloc[i-2]; middle=f.iloc[i-1]
            side=1 if middle.close>middle.open else -1 if middle.close<middle.open else 0
            qualifies=side and pd.notna(middle.body) and middle.body>=c.middle_body_min
            separated=(r.low>=first.high) if side==1 else (r.high<=first.low)
            if qualifies and separated:
                serial+=1
                lo,hi=(float(first.high),float(r.low)) if side==1 else (float(r.high),float(first.low))
                gap=dict(id=serial,side=side,created_bar=i,first_bar=i-2,middle_bar=i-1,lower=lo,upper=hi,remaining=hi-lo,equality=lo==hi)
                active.append(gap)
                events.append(dict(kind="microgap_confirmed",bar=i,gap=dict(gap),source_rule="E15.729_745",research_middle_body_min=c.middle_body_min))
        rows.append(dict(bar=i,time=r.Index,events=tuple(events),active=tuple(dict(g) for g in active),up_count=sum(g["side"]==1 for g in active),down_count=sum(g["side"]==-1 for g in active)))
    return pd.DataFrame(rows,columns=["bar","time","events","active","up_count","down_count"],index=frame.index)
