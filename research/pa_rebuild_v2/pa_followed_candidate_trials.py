"""Add completed followed-breakout failure episodes to native candidates.

Eight bars is a fixed research expiry. Native scanner, six filters and execution
remain intact. Current visible zone geometry is used, with birth before episode.
"""
from pa_engine.setups.base import make_signal
MODES=('baseline','add_followed_reclaim','add_followed_reclaim_any_color')

def followed_episode(ctx,i,zone,side):
    b=ctx.bars;level=float(zone.low if side==1 else zone.high)
    if i<3 or side*(float(b.close[i])-level)<=0:return None
    j=i-1
    while j>=0 and i-j<=8 and side*(float(b.close[j])-level)<0:j-=1
    start=j+1
    if start>=i-1 or j<0 or i-start>8:return None
    if zone.born_idx>j or side*(float(b.close[j])-level)<=0:return None
    pairs=[k for k in range(start+1,i) if side*(float(b.close[k])-float(b.open[k]))<0]
    if not pairs:return None
    return dict(start=start,before=j,follow=pairs[0],reclaim=i,level=level,
                zone_born_bar=int(zone.born_idx),available_bar=i)

class AddFollowedReclaim:
    def __init__(self,original,any_color=False):
        self.original=original;self.any_color=any_color;self.ledger=[]
    def __call__(self,ctx,i):
        original=list(self.original(ctx,i));out=list(original)
        existing={(s.zone_id,s.side) for s in original}
        sp=ctx.p.setups.failed_breakout;b=ctx.bars;atr=float(ctx.f.atr[i])
        for z in ctx.zones(i):
            for side in sp.sides:
                if (z.id,side) in existing:continue
                ev=followed_episode(ctx,i,z,side)
                if ev is None:continue
                reason=None
                if not self.any_color and side*(float(b.close[i])-float(b.open[i]))<=0:
                    reason='reclaim_body_wrong_direction'
                ext=float(b.low[ev['start']:i+1].min()) if side==1 else float(b.high[ev['start']:i+1].max())
                if side*(ev['level']-ext)<sp.min_pierce_atr*atr:reason='insufficient_pierce'
                sig=None
                if reason is None:
                    sig=make_signal(ctx,setup='failed_breakout',side=side,i=i,
                        entry=float(b.high[i])+b.tick if side==1 else float(b.low[i])-b.tick,
                        stop=ext-side*sp.sl_buffer_atr*atr,valid_bars=sp.entry_valid_bars,zone_id=z.id,
                        extra={'zone_kind':z.kind,'pa_added_followed_episode':ev})
                    if sig is None:reason='legacy_geometry_rejected'
                row=dict(bar=i,side=side,zone_id=z.id,evidence=ev,reason=reason or 'candidate')
                if sig is not None:
                    row['signal_id']=sig.id;out.append(sig);existing.add((z.id,side))
                self.ledger.append(row)
        return out
