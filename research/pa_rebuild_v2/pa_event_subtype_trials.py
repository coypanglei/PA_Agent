"""Fixed failed-breakout event subtypes on original legacy candidates.

Eight completed bars is a declared observation window, not a course constant.
Only original failed_breakout signals that passed the legacy six-filter chain
are classified. No retrospective relabeling or changes to order geometry.
"""
MODES=('baseline','wick_only','close_without_follow_only','followed_reclaim_only','avoid_followed_reclaim')

def classify_event(sig,ctx,i):
    zone=next((z for z in ctx.zones(i) if z.id==sig.zone_id),None)
    if zone is None:return dict(category='unknown',reason='original_zone_unavailable')
    side=int(sig.side)
    level=float(zone.low if side==1 else zone.high)
    start=max(0,i-8,int(zone.born_idx))
    b=ctx.bars
    outside=[j for j in range(start,i) if side*(float(b.close[j])-level)<0]
    # A follow-through needs a separate subsequent close outside and a candle
    # body in the direction of the original outward break (against reversal).
    pairs=[(j,j+1) for j in outside if j+1<i and side*(float(b.close[j+1])-level)<0
           and side*(float(b.close[j+1])-float(b.open[j+1]))<0]
    category='followed_reclaim' if pairs else ('close_without_follow' if outside else 'wick_only')
    return dict(category=category,level=level,zone_born_bar=int(zone.born_idx),
                observed_start=start,observed_end=i,available_bar=i,
                outside_bars=outside,follow_pairs=pairs,
                reclaim_close=float(b.close[i]),reclaim_inside=side*(float(b.close[i])-level)>0)

class EventSubtypeFilter:
    def __init__(self,mode):
        if mode not in MODES:raise ValueError('unknown event mode')
        self.mode=mode;self.ledger=[]
    def __call__(self,sig,ctx,i):
        if sig.setup!='failed_breakout':return None
        ev=classify_event(sig,ctx,i);category=ev['category'];reason=None
        target={'wick_only':'wick_only','close_without_follow_only':'close_without_follow',
                'followed_reclaim_only':'followed_reclaim'}.get(self.mode)
        # Unknown classification is explicitly preserved for baseline/avoid mode,
        # and rejected for exact-subtype arms. It is never silently assigned.
        if target is not None and category!=target:reason='pa_event_subtype_excluded'
        if self.mode=='avoid_followed_reclaim' and category=='followed_reclaim':reason='pa_event_followed_reclaim_excluded'
        sig.meta['pa_event_subtype']=ev
        self.ledger.append(dict(signal_id=sig.id,bar=i,side=sig.side,mode=self.mode,
                                reason=reason or 'eligible',evidence=ev))
        return reason
