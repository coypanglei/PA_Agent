"""Research-only E19 scan wrappers for the unchanged legacy Engine."""
from types import SimpleNamespace
import pandas as pd
from e19_legacy_adapter import adapt_e19_candidates, adapt_e19_native


def make_e19_scan_wrapper(original_scan, annotations, context, decision_ledger, *, allowed_backgrounds=('breakout','narrow_channel','broad_channel'), legacy_regimes=('trend_up','trend_down','spike_up','spike_down')):
    """Append E19 second-entry candidates using strict legacy-compatible gates."""
    by_bar={}
    for row in annotations.signals.itertuples(index=False): by_bar.setdefault(int(row.bar),[]).append(row)
    def scan_with_e19(ctx,i):
        old=list(original_scan(ctx,i))
        if i not in by_bar: return old
        batch=SimpleNamespace(signals=pd.DataFrame([row._asdict() for row in by_bar[i]]))
        candidates,audit=adapt_e19_candidates(batch,ctx,i)
        background=str(context.iloc[i].background)
        setup_params=ctx.p.setups.trend_pullback
        legacy_regime=ctx.f.regime_name(i)
        allowed_sides=set(setup_params.sides);allowed_regimes=set(legacy_regimes)
        always_in=int(ctx.f.always_in[i]);accepted=[]
        for sig in candidates:
            reason=None
            if background not in allowed_backgrounds: reason='e19_pa_background_not_enabled'
            elif legacy_regime not in allowed_regimes: reason='legacy_setup_regime_disagrees'
            elif sig.side not in allowed_sides: reason='legacy_trend_setup_side_disabled'
            elif setup_params.always_in=='with' and sig.side!=always_in: reason='legacy_setup_always_in_with'
            elif setup_params.always_in=='not_against' and always_in!=0 and sig.side==-always_in: reason='legacy_setup_always_in_not_against'
            if reason:
                audit.append({'signal_id':sig.id,'candidate_id':sig.meta.get('pa_candidate_id'),'bar':i,'reason':reason,'background':background,'legacy_regime':legacy_regime,'always_in':always_in})
                continue
            sig.meta['pa_context_background']=background
            sig.meta['pa_legacy_regime']=legacy_regime
            accepted.append(sig)
        decision_ledger.extend(audit)
        return old+accepted
    return scan_with_e19


def make_e19_native_scan_wrapper(original_scan, annotations, decision_ledger, *, allowed_backgrounds=('breakout','narrow_channel','broad_channel')):
    """Append E19 native candidates without old setup regime/always-in or stop-geometry prefilters."""
    by_bar={}
    for row in annotations.signals.itertuples(index=False): by_bar.setdefault(int(row.bar),[]).append(row)
    def scan_with_native(ctx,i):
        old=list(original_scan(ctx,i))
        if i not in by_bar: return old
        batch=SimpleNamespace(signals=pd.DataFrame([row._asdict() for row in by_bar[i]]))
        added,audit=adapt_e19_native(batch,ctx,i)
        kept=[];submitted={row['signal_id']:row for row in audit if row.get('reason')=='submitted'}
        for sig in added:
            bg=str(sig.meta.get('pa_e19_background',''))
            if bg in allowed_backgrounds:
                kept.append(sig)
            else:
                row=submitted[sig.id]
                row['reason']='e19_pa_background_not_enabled';row['background']=bg
        decision_ledger.extend(audit)
        return old+kept
    return scan_with_native
