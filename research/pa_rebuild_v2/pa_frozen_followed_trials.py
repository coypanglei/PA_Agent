"""Research scanner with zone geometry fixed at the pre-break close."""
from pa_engine.setups.base import make_signal
from pa_engine.zones.build import zones_at

MODES=('baseline','add_frozen_followed_reclaim','add_frozen_followed_reclaim_any_color')

class AddFrozenFollowedReclaim:
    def __init__(self,original,any_color=False):
        self.original=original
        self.any_color=any_color
        self.ledger=[]
        self.zone_cache={}

    def snapshot(self,ctx,bar):
        if bar not in self.zone_cache:
            self.zone_cache[bar]=tuple(zones_at(ctx.bars,ctx.f,bar,ctx.p.zones))
        # A reclaim needs no more than eight preceding bars.
        for old in list(self.zone_cache):
            if old<bar-20:self.zone_cache.pop(old)
        return self.zone_cache[bar]

    def __call__(self,ctx,i):
        original=list(self.original(ctx,i))
        out=list(original)
        seen={(s.zone_id,s.side) for s in original}
        b=ctx.bars;sp=ctx.p.setups.failed_breakout
        atr=float(ctx.f.atr[i])
        for start in range(max(1,i-8),i-1):
            before=start-1
            for zone in self.snapshot(ctx,before):
                if zone.born_idx>before:continue
                for side in sp.sides:
                    key=(zone.id,side)
                    if key in seen:continue
                    level=float(zone.low if side==1 else zone.high)
                    if side*(float(b.close[before])-level)<=0:continue
                    if side*(float(b.close[i])-level)<=0:continue
                    outside=all(side*(float(b.close[j])-level)<0 for j in range(start,i))
                    if not outside:continue
                    follow=[j for j in range(start+1,i)
                            if side*(float(b.close[j])-float(b.open[j]))<0]
                    if not follow:continue
                    ev=dict(start=start,before=before,follow=follow[0],reclaim=i,
                            level=level,zone_id=zone.id,zone_low=float(zone.low),
                            zone_high=float(zone.high),zone_sources=list(zone.sources),
                            zone_known_bar=before,zone_born_bar=int(zone.born_idx),available_bar=i)
                    reason=None
                    if not self.any_color and side*(float(b.close[i])-float(b.open[i]))<=0:
                        reason='reclaim_body_wrong_direction'
                    ext=float(b.low[start:i+1].min()) if side==1 else float(b.high[start:i+1].max())
                    if side*(level-ext)<sp.min_pierce_atr*atr:reason='insufficient_pierce'
                    sig=None
                    if reason is None:
                        sig=make_signal(ctx,setup='failed_breakout',side=side,i=i,
                            entry=float(b.high[i])+b.tick if side==1 else float(b.low[i])-b.tick,
                            stop=ext-side*sp.sl_buffer_atr*atr,valid_bars=sp.entry_valid_bars,
                            zone_id=zone.id,extra={'zone_kind':zone.kind,'pa_frozen_episode':ev})
                        if sig is None:reason='legacy_geometry_rejected'
                    row=dict(bar=i,side=side,zone_id=zone.id,evidence=ev,reason=reason or 'candidate')
                    if sig is not None:
                        row['signal_id']=sig.id;out.append(sig);seen.add(key)
                    self.ledger.append(row)
        return out
