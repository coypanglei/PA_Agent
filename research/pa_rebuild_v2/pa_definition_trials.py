"""Research hypotheses for PA definitions. Original execution engine unchanged."""
from pa_engine.setups.base import make_signal

MODES=('baseline','close_break_reclaim','close_break_reclaim_any_color','range_outer_thirds')

def reclaim_scan(ctx,i,*,any_color=False,ledger=None):
    p=ctx.p.setups.failed_breakout;b=ctx.bars;f=ctx.f
    k=p.max_bars
    if i-k<0:return []
    out=[];close=float(b.close[i]);op=float(b.open[i]);atr=float(f.atr[i]);tick=b.tick
    for z in ctx.zones(i):
        if z.born_idx>i-k:continue
        for side in p.sides:
            level=float(z.low if side==1 else z.high)
            before=float(b.close[i-k])
            # Original side of the boundary -> a completed close beyond it -> reclaim.
            outside=[j for j in range(i-k+1,i) if side*(float(b.close[j])-level)<0]
            valid=side*(before-level)>0 and side*(close-level)>0 and bool(outside)
            if not valid:continue
            if not any_color and side*(close-op)<=0:continue
            ext=float(b.low[i-k+1:i+1].min()) if side==1 else float(b.high[i-k+1:i+1].max())
            if side*(level-ext)<p.min_pierce_atr*atr:continue
            sig=make_signal(ctx,setup='failed_breakout',side=side,i=i,
                entry=float(b.high[i])+tick if side==1 else float(b.low[i])-tick,
                stop=ext-side*p.sl_buffer_atr*atr,valid_bars=p.entry_valid_bars,zone_id=z.id,
                extra={'zone_kind':z.kind,'pa_definition':'close_break_reclaim','pa_outside_bar':outside[-1],'pa_reclaim_bar':i,'pa_level':level})
            if sig:
                out.append(sig)
                if ledger is not None:ledger.append(dict(bar=i,signal_id=sig.id,side=side,level=level,outside_bar=outside[-1],reason='candidate'))
    return out[:2]

class RangeOuterThirds:
    def __init__(self):self.ledger=[]
    def __call__(self,sig,ctx,i):
        if sig.setup!='range_fade':return None
        # Fixed 60 completed prior bars is an explicit research range proxy.
        a=max(0,i-60);lo=float(ctx.bars.low[a:i].min());hi=float(ctx.bars.high[a:i].max())
        width=hi-lo
        if width<=0:return 'pa_range_undefined'
        # Entry level is already the executable stop/limit quote in legacy broker.
        fraction=(float(sig.entry)-lo)/width
        ok=fraction<=1/3 if sig.side==1 else fraction>=2/3
        reason=None if ok else 'pa_range_entry_not_outer_third'
        self.ledger.append(dict(bar=i,signal_id=sig.id,side=sig.side,entry=sig.entry,low=lo,high=hi,fraction=fraction,reason=reason or 'eligible'))
        return reason
