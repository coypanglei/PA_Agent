"""Continuous-episode failed-breakout subtypes on original legacy candidates.

Eight bars caps the observed episode history. A return inside terminates it.
The wick_only label means no immediately preceding outside-close episode,
not proof that every current pierce is intrabar-only. Left censoring is recorded.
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
    # Bind the evidence to the immediately preceding continuous outside episode.
    # A historical inside close terminates an earlier episode. If bar i-1 is
    # already inside, this signal has no immediate close-reclaim episode.
    prior=i-1
    if prior<start or side*(float(b.close[prior])-level)>=0:
        category='wick_only'
        outside=[];pairs=[];episode_start=None
    else:
        episode_start=prior
        while episode_start>start and side*(float(b.close[episode_start-1])-level)<0:
            episode_start-=1
        outside=list(range(episode_start,i))
        pairs=[(j,j+1) for j in outside if j+1<i and
               side*(float(b.close[j+1])-float(b.open[j+1]))<0]
        category='followed_reclaim' if pairs else 'close_without_follow'
    return dict(category=category,level=level,zone_born_bar=int(zone.born_idx),
                observed_start=start,observed_end=i,available_bar=i,
                episode_start=episode_start,episode_end=i if episode_start is not None else None,
                episode_left_censored=episode_start==start if episode_start is not None else False,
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