"""Round-two structural-range hypotheses for unchanged v064 execution."""
from math import isfinite

MODES=('baseline','structural_range_position','structural_range_space','structural_range_both')

class StructuralRangeGate:
    def __init__(self,observations,mode):
        if mode not in MODES[1:]:raise ValueError('unknown mode')
        self.observations=observations
        self.mode=mode
        self.ledger=[]
    def __call__(self,sig,ctx,i):
        if sig.setup!='range_fade':return None
        row=self.observations.iloc[i]
        ev=row.evidence
        bounds=ev.get('range_bounds')
        known=ev.get('range_bounds_known_bar')
        reason=None;fraction=None;space=None;risk=None;lo=None;hi=None;fill=None;target=None
        # Missing/unconfirmed range is explicitly uncovered, preserving baseline.
        covered=(row.background=='range' and bounds is not None and known is not None and known<=i)
        if covered:
            lo,hi=map(float,bounds)
            covered=isfinite(lo) and isfinite(hi) and hi>lo
        if covered:
            side=sig.side
            spread=float(ctx.bars.spread[i]) or ctx.p.costs.default_spread
            spread+=ctx.p.costs.spread_add
            slip=ctx.p.costs.slippage_atr*float(ctx.f.atr[i])
            # Stop entry level already is ask for buys / bid for sells in legacy broker.
            fill=float(sig.entry)+side*slip if sig.entry_type=='stop' else float(sig.entry)
            bid_entry=fill-spread if side==1 else fill
            fraction=(bid_entry-lo)/(hi-lo)
            midpoint=(lo+hi)/2
            exit_quote=midpoint if side==1 else midpoint+spread
            space=side*(exit_quote-fill)
            risk=side*(fill-float(sig.stop))+slip
            position_ok=(0<=fraction<=1/3) if side==1 else (2/3<=fraction<=1)
            if self.mode in ('structural_range_position','structural_range_both') and not position_ok:
                reason='structural_range_entry_not_outer_third'
            if reason is None and self.mode in ('structural_range_space','structural_range_both'):
                if risk<=0 or space<risk:reason='structural_range_midpoint_space_below_1R'
            target=exit_quote
        self.ledger.append(dict(signal_id=sig.id,bar=i,mode=self.mode,side=sig.side,covered=covered,
            range_known_bar=known,low=lo,high=hi,fraction=fraction,expected_fill=fill,
            midpoint_exit_quote=target,space=space,risk=risk,reason=reason or ('eligible' if covered else 'uncovered_baseline_preserved')))
        return reason
