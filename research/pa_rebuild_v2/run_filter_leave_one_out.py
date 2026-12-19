"""Exhaustive native-setup combinations using original v064 Engine and SimBroker."""
from pathlib import Path
import sys, json, hashlib, itertools, argparse
from dataclasses import replace
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import pandas as pd
from pa_engine.config import load_params
from pa_engine.data.store import load_frame,try_load_frame,load_spec
from pa_engine.features.compute import compute_features
from pa_engine.setups.library import SETUPS
from pa_followed_candidate_trials import AddFollowedReclaim
FILTER_NAMES=('DowntrendWideLongFilter','VarianceRatioFilter','PaRangeTradeGate','AtrFloorGate','RegimeSwitch','H1AlignGate')
MODES=tuple(kind+'_without_'+name for kind in ('original','new') for name in FILTER_NAMES)
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import MoneyConfig,simulate_money,money_metrics
from common_candidates import build_statefree_filters
from legacy_pa_overlay import spread_points_to_capped_price

NAMES=tuple(SETUPS)

def configure(names):
    p=load_params(ROOT/'config/engine/params/v064.json')
    for name in NAMES:
        getattr(p.setups,name).enabled=name in names
    p.llm.veto=p.llm.context=p.llm.tp1='off'
    return p

def source_hashes():
    paths=[ROOT/'config/engine/params/v064.json',Path(__file__).resolve(),HERE/'pa_followed_candidate_trials.py',HERE/'common_candidates.py',HERE/'legacy_pa_overlay.py']
    for folder in ('core','engine','exec','risk','setups','features','backtest','zones'):
        paths.extend((ROOT/'pa_engine'/folder).rglob('*.py'))
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--out',required=True)
    ap.add_argument('--start',default='2009-03-15T21:00:00Z')
    ap.add_argument('--end',default='2026-12-11T00:00:00Z')
    ap.add_argument('--cap',type=float,default=.1)
    ap.add_argument('--masks',default='')
    a=ap.parse_args()
    out=Path(a.out);out.mkdir(parents=True,exist_ok=False)
    before=source_hashes()
    (out/'source_start.json').write_text(json.dumps(before,indent=2))
    p=configure(('range_fade','failed_breakout'))
    start=int(pd.Timestamp(a.start).timestamp()*1000);end=int(pd.Timestamp(a.end).timestamp()*1000)
    bars=load_frame(p.symbol,p.timeframe,end_ms=end)
    m1=try_load_frame(p.symbol,'M1',end_ms=end)
    if m1 is None:raise RuntimeError('M1 data required')
    f=compute_features(bars,p.features,p.regime)
    bars=replace(bars,spread=spread_points_to_capped_price(bars.spread,cap=a.cap))
    m1=replace(m1,spread=spread_points_to_capped_price(m1.spread,cap=a.cap))
    spec=load_spec(p.symbol)
    masks=list(range(len(MODES)))
    original_failed=SETUPS['failed_breakout']
    rows=[]
    for mask in masks:
        names=['range_fade','failed_breakout']
        mode=MODES[mask]
        candidate_ledger=[]
        SETUPS['failed_breakout']=original_failed
        range_gate=None
        if mode.startswith('new_'):
            range_gate=AddFollowedReclaim(original_failed,any_color=False)
            SETUPS['failed_breakout']=range_gate
        omitted=mode.split('_without_',1)[1]
        filters=[flt for flt in build_statefree_filters(configure(names)) if type(flt).__name__!=omitted]
        p=configure(names);p.costs.default_spread=a.cap;p.costs.spread_add=0.
        result=run_backtest(p,bars,start_ms=start,end_ms=end,m1=m1,features=f,
            filters=filters,keep_events=False,spec=spec,equity=4000.,compound=True)
        t=result.trades
        t.to_csv(out/('mask_'+str(mask)+'_trades.csv'),index=False)
        mc=MoneyConfig(start_equity=4000.,risk_pct=p.risk.risk_pct,tp1_frac=p.exits.tp1_frac,
            max_overshoot=p.risk.max_risk_overshoot_ratio,commission_per_lot=0.,compound=True,leverage=100.)
        cash=money_metrics(simulate_money(t,spec,mc),mc,max((end-start)/(7*86400000),1.)) if len(t) else {}
        years={}
        if len(t):
            for y,q in t.groupby(pd.to_datetime(t.exit_ts,unit='ms',utc=True).dt.year):
                years[str(y)]={'n':len(q),'r':float(q.r.sum())}
        rr=t.r if len(t) else pd.Series(dtype=float)
        losses=-float(rr[rr<0].sum())
        path=rr.cumsum();dd=float((path-path.cummax().clip(lower=0)).min()) if len(t) else 0.
        row=dict(mask=mask,mode=mode,strategy_filters=[type(v).__name__ for v in filters],setups=names,n=len(t),sum_r=float(rr.sum()),mean_r=float(rr.mean()) if len(t) else None,
            profit_factor=float(rr[rr>0].sum())/losses if losses else None,closed_trade_dd_r=dd,
            cash=cash,years=years,placed=result.placed,cancelled=dict(result.cancelled),
            blocked=dict(result.blocked),vetoed=dict(result.vetoed),seconds=result.seconds,
            m1_coverage=result.m1_coverage,bars=result.bars,params_sha=p.sha(),
            setup_contribution=t.groupby('setup').r.agg(['count','sum']).to_dict('index') if len(t) else {})
        rows.append(row)
        ledger=candidate_ledger+(range_gate.ledger if range_gate is not None else [])
        (out/('mask_'+str(mask)+'_ledger.jsonl')).write_text(chr(10).join(json.dumps(v) for v in ledger))
        (out/('mask_'+str(mask)+'.json')).write_text(json.dumps(row,indent=2,default=str))
        print(json.dumps(dict(mask=mask,setups=names,n=row['n'],r=row['sum_r'],net=cash.get('net_profit'),dd=cash.get('max_dd_pct'),seconds=result.seconds)),flush=True)
    SETUPS['failed_breakout']=original_failed
    after=source_hashes()
    (out/'summary.json').write_text(json.dumps(dict(setup_order=NAMES,start_ms=start,end_ms=end,cap=a.cap,
        initial_equity=4000.,compound=True,scope='Original/new candidates; remove exactly one legacy strategy filter per arm; account/session/scan geometry/M1/exits/reentry retained',
        source_unchanged=before==after,runs=rows),indent=2,default=str))
    pd.DataFrame([dict(mask=r['mask'],setups='+'.join(r['setups']),n=r['n'],sum_r=r['sum_r'],mean_r=r['mean_r'],
        pf=r['profit_factor'],net_profit=r['cash'].get('net_profit'),max_dd_pct=r['cash'].get('max_dd_pct')) for r in rows]).to_csv(out/'ranking.csv',index=False)
    if before!=after:raise RuntimeError('Source changed during search')

if __name__=='__main__':main()