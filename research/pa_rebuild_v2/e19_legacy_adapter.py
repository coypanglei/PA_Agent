"""Research-only E19 H2/L2 candidates mapped to the legacy Signal contract.

This adapter may be used only when E19 available_close equals the legacy M15
bar-close. The original Engine and SimBroker then own account state, fill, expiry,
position limits, stop/target and re-entry. Intrabar trigger equivalence to the
course remains approximate because video OHLC attempts are bid-bar crosses while
the old broker executes buy stops on ask including the configured spread.
"""
from __future__ import annotations
from hashlib import sha1
import numpy as np
import pandas as pd
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx, make_signal

VERSION='e19_legacy_signal_adapter_v1'

def adapt_e19_candidates(annotations, ctx:Ctx, i:int, *, max_stop_atr:float=3.0):
    """Return eligible E19 second-attempt stop Signals and every excluded reason."""
    if not isinstance(ctx,Ctx) or type(i) is not int or not 0<=i<len(ctx.bars):
        raise ValueError('valid legacy context and bar index required')
    rows=annotations.signals.loc[annotations.signals.bar==i]
    emitted=[];audit=[]
    bar_open=int(ctx.bars.ts[i]);bar_close=ctx.bar_close_ts(i)
    for q in rows.itertuples(index=False):
        reason=None
        if not bool(q.trade_eligible) or int(q.attempt_number)!=2: reason='not_second_attempt'
        elif pd.isna(q.available_close): reason='close_time_unknown'
        elif pd.Timestamp(q.available_close).value//1_000_000 != bar_close: reason='legacy_close_time_mismatch'
        elif int(q.expiry_bar)!=i+1: reason='candidate_not_next_bar_only'
        elif not pd.notna(q.stop) or not pd.notna(q.target) or float(q.initial_risk)<=0: reason='candidate_geometry_invalid'
        if reason:
            audit.append({'signal_id':int(q.signal_id),'bar':i,'reason':reason,'attempt_number':int(q.attempt_number)})
            continue
        sig=make_signal(ctx,setup='trend_pullback',side=int(q.side),i=i,entry=float(q.entry),stop=float(q.stop),valid_bars=1,extra={'max_stop_atr':max_stop_atr,
            'pa_new_setup':True,'pa_source_setup':'video_second_entry','pa_rule_version':VERSION,'pa_source_rules':tuple(q.rule_ids),
            'pa_attempt_number':2,'pa_candidate_id':int(q.signal_id),'pa_evidence':q.evidence,
            'pa_e19_stop_reference':float(q.stop),'pa_legacy_max_stop_atr':float(max_stop_atr),
            'pa_available_close_ms':bar_close,'pa_intrabar_fill_model':'legacy_sim_broker_m1','pa_e19_target_reference':float(q.target),
            'pa_target_proxy':'legacy v064 R exit ladder; E19 target not used in execution','pa_legacy_filter_scope':'global chain only; setup-named H1/weekly filters may not include trend_pullback alias'
        })
        if sig is None:
            audit.append({'signal_id':int(q.signal_id),'bar':i,'reason':'legacy_geometry_cap_rejected','attempt_number':2})
            continue
        stable='e19:'+sha1(f'{int(q.time.value)}|{q.side}|{int(q.signal_id)}'.encode()).hexdigest()[:20]
        sig.id=stable
        emitted.append(sig)
        audit.append({'signal_id':stable,'candidate_id':int(q.signal_id),'bar':i,'reason':'submitted','attempt_number':2,'expires_ts':sig.expires_ts,'entry':sig.entry,'stop_requested':float(q.stop),'stop_legacy':sig.stop,'tp1_legacy':sig.tp1,'tp_remote_legacy':sig.tp_remote,'tp_target_reference_e19':float(q.target)})
    return emitted,audit

def adapt_e19_native(annotations, ctx:Ctx, i:int):
    """Research native E19 second-attempt Signal, preserving its structural stop/target.

    Deliberately bypasses legacy make_signal stop-floor/stop-cap and setup regime/
    always-in prefilters. Original Engine still applies account risk, pending expiry,
    concurrency, M1 fills and its TP1/runner/reentry logic.
    """
    from pa_engine.features.compute import snapshot
    from hashlib import sha1
    rows=annotations.signals.loc[annotations.signals.bar==i]
    emitted=[];audit=[]
    bar_close=ctx.bar_close_ts(i)
    for q in rows.itertuples(index=False):
        reason=None
        if not bool(q.trade_eligible) or int(q.attempt_number)!=2: reason='not_second_attempt'
        elif pd.isna(q.available_close): reason='close_time_unknown'
        elif pd.Timestamp(q.available_close).value//1_000_000 != bar_close: reason='legacy_close_time_mismatch'
        elif int(q.expiry_bar)!=i+1: reason='candidate_not_next_bar_only'
        elif not pd.notna(q.stop) or not pd.notna(q.target) or float(q.initial_risk)<=0: reason='candidate_geometry_invalid'
        if reason:
            audit.append({'signal_id':int(q.signal_id),'bar':i,'reason':reason,'attempt_number':int(q.attempt_number)})
            continue
        entry=float(q.entry);stop=float(q.stop);side=int(q.side);risk=side*(entry-stop)
        if not np.isfinite(risk) or risk<=0 or not np.isfinite(entry):
            audit.append({'signal_id':int(q.signal_id),'bar':i,'reason':'candidate_geometry_invalid','attempt_number':2})
            continue
        ex=ctx.p.exits
        legacy_id='e19nat:'+sha1(f'{int(q.time.value)}|{side}|{int(q.signal_id)}'.encode()).hexdigest()[:20]
        sig=Signal(
            id=legacy_id,setup='video_second_entry_native',side=side,entry_type='stop',entry=entry,stop=stop,
            tp1=entry+side*ex.tp1_r*risk,tp_remote=entry+side*ex.tp_remote_r*risk,
            ts=bar_close,expires_ts=bar_close+int(ctx.bars.tf_ms),
            meta={'features':snapshot(ctx.f,i),'pa_new_setup':True,'pa_native_e19_geometry':True,
                  'pa_source_setup':'video_second_entry','pa_attempt_number':2,'pa_candidate_id':int(q.signal_id),
                  'pa_source_rules':tuple(q.rule_ids),'pa_evidence':q.evidence,
                  'pa_e19_stop_reference':stop,'pa_e19_target_reference':float(q.target),'pa_e19_background':str(q.background),
                  'pa_target_proxy':'legacy v064 R exit ladder; E19 target only reference',
                  'pa_geometry_policy':'E19 structural stop; no legacy stop floor/cap; no setup-regime prefilter',
                  'pa_rule_version':VERSION+':native'})
        emitted.append(sig)
        audit.append({'signal_id':legacy_id,'candidate_id':int(q.signal_id),'bar':i,'reason':'submitted','entry':entry,
                      'stop':stop,'risk':risk,'expires_ts':sig.expires_ts,'tp1':sig.tp1,'tp_remote':sig.tp_remote,
                      'e19_target_reference':float(q.target),'e19_background':str(q.background)})
    return emitted,audit
