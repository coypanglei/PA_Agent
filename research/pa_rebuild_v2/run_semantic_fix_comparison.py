"""Research-only full-history comparison after PA semantic fixes.

Runs the current context-managed baseline and current opportunity-qualified variant
on one prepared dataset. It does not overwrite frozen legacy or prior PA results.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time
import gc

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import pandas as pd
from validate_qualified import load_data,config_for,ranges,statistics,dump,prepare_once
from pa_engine.price_action.reconstructed import execute_reconstructed
from pa_engine.price_action.qualified import execute_qualified
from pa_engine.price_action.opportunity import OpportunityConfig

CASES=('context_managed_current','qualified_current')

def hashes():
    names=('__init__.py','config.py','types.py','features.py','strategy.py','execution.py',
           'structural.py','context.py','video_entries.py','managed_execution.py','reconstructed.py',
           'qualified.py','opportunity.py')
    paths=[ROOT/'pa_engine/__init__.py']+[ROOT/'pa_engine/price_action'/n for n in names]
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--label',required=True)
    ap.add_argument('--rows',type=int)
    ap.add_argument('--start')
    ap.add_argument('--fast-prep',action='store_true')
    a=ap.parse_args()
    dest=HERE/('pa_semantic_'+a.label)
    dest.mkdir(exist_ok=False)
    before=hashes();dump(dest/'source_start.json',before)
    frame,spec,slip,audit=load_data()
    if a.start: frame=frame.loc[frame.index>=pd.Timestamp(a.start,tz='UTC')]
    if a.rows: frame=frame.iloc[:a.rows].copy()
    audit.update(evaluated_rows=len(frame),evaluated_start=str(frame.index.min()),evaluated_end=str(frame.index.max()))
    dump(dest/'data_audit.json',audit)
    cfg=config_for(spec,slip)
    dump(dest/'frozen_config.json',dict(config_summary=dict(initial_equity=cfg.pa_config.execution.initial_equity,
        risk_cash=cfg.pa_config.execution.risk_cash,risk_fraction=cfg.pa_config.execution.risk_fraction,
        slippage=cfg.pa_config.execution.slippage,close_at_end=cfg.close_at_end),
        cases=CASES,opportunity=dict(min_net_reward_risk=.5,min_average_bar_space=1.,average_bar_period=20),
        data_audit=audit,warning='same code now includes entry-kind metadata, expected-fill space and pending premise/space rechecks'))
    t0=time.perf_counter();prepared=prepare_once(frame,cfg,a.fast_prep)
    features,ann,context,structure=prepared
    prep_seconds=time.perf_counter()-t0
    dump(dest/'prep_metadata.json',dict(seconds=prep_seconds,rows=len(frame),candidates=len(ann.signals),fast_prep=a.fast_prep))
    print(json.dumps(dict(event='prepared',seconds=prep_seconds,rows=len(frame),candidates=len(ann.signals))),flush=True)
    summaries=[];exec_meta={}
    for case in CASES:
        gc.collect();t=time.perf_counter()
        if case=='context_managed_current':
            result=execute_reconstructed(features,ann,cfg,context,structure)
        else:
            result=execute_qualified(features,ann,context,structure,cfg,OpportunityConfig())
        seconds=time.perf_counter()-t
        result.trades.to_csv(dest/(case+'_trades.csv'),index=False)
        result.signals.drop(columns=['evidence','context_evidence'],errors='ignore').to_csv(dest/(case+'_signals.csv'),index=False)
        exec_meta[case]=dict(seconds=seconds,trades=len(result.trades),sum_r=float(result.trades.r_multiple.sum()),
            status_counts=result.signals.status.value_counts().to_dict(),
            status_reason_counts=result.signals.status_reason.value_counts().to_dict())
        if case=='qualified_current':
            opp=[]
            for q in result.signals.itertuples():
                ev=q.evidence if isinstance(q.evidence,dict) else {}
                if 'opportunity_audit' in ev: opp.append(ev['opportunity_audit'])
            if opp:
                pd.DataFrame(opp).to_csv(dest/'qualified_opportunity_audit.csv',index=False)
        for split,(start,end) in ranges(frame).items():
            summaries.append(dict(case=case,split=split,**statistics(result.trades,start,end,cfg.pa_config.execution.initial_equity)))
        print(json.dumps(dict(event='executed',case=case,trades=len(result.trades),sum_r=float(result.trades.r_multiple.sum()),seconds=seconds)),flush=True)
        del result
    after=hashes();dump(dest/'source_end.json',dict(hashes=after,matches_start=before==after))
    dump(dest/'results.json',summaries)
    pd.DataFrame(summaries).to_csv(dest/'results.csv',index=False)
    dump(dest/'execution.json',exec_meta)
    if before!=after: raise RuntimeError('Source changed during run')
    print(json.dumps(dict(event='complete',rows=len(frame),source_unchanged=True,prep_seconds=prep_seconds,execution=exec_meta)),flush=True)

if __name__=='__main__':main()
