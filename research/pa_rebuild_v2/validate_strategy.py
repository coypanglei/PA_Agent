"""Historical data audit and reproducible validation utilities."""
import sys, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT.parent/'_pydeps')]
import numpy as np
import pandas as pd
from pa_engine.data.store import load_spec
OUT=Path(__file__).resolve().parent
REV='v3_final_'
HIST=ROOT/'data'/'history'
def load_bars(symbol):
    df=pd.read_parquet(HIST/f'{symbol}_M15.parquet')
    if df.ts.duplicated().any() or not df.ts.is_monotonic_increasing:
        raise ValueError(f'{symbol}: timestamps must be unique and increasing')
    point=load_spec(symbol).point
    df=df.set_index(pd.to_datetime(df.ts,unit='ms',utc=True))
    return df[['open','high','low','close']].assign(spread=df.spread.fillna(0).to_numpy()*point)
def audit():
    rows=[]
    for path in sorted(HIST.glob('*_M15.parquet')):
        symbol=path.stem.rsplit('_',1)[0]
        try:
            d=pd.read_parquet(path); ts=d.ts
            dt=pd.to_datetime(ts,unit='ms',utc=True)
            dif=ts.diff().dropna()
            valid=(d.high>=d[['open','close','low']].max(axis=1)) & (d.low<=d[['open','close','high']].min(axis=1))
            rows.append(dict(symbol=symbol,rows=len(d),start=str(dt.min()),end=str(dt.max()),duplicates=int(ts.duplicated().sum()),non_increasing=int((dif<=0).sum()),missing_ohlc=int(d[['open','high','low','close']].isna().any(axis=1).sum()),invalid_ohlc=int((~valid).sum()),missing_spread=int(d.spread.isna().sum()),negative_spread=int((d.spread<0).sum()),zero_spread=int((d.spread==0).sum()),gaps_over_15m=int((dif>900000).sum()),largest_gap_hours=float(dif.max()/3600000),point=load_spec(symbol).point,spec_exists=(HIST/f'{symbol}_spec.json').exists(),year_rows={str(k):int(v) for k,v in dt.dt.year.value_counts().sort_index().items()}))
        except Exception as e: rows.append(dict(symbol=symbol,error=repr(e)))
    (OUT/'data_audit.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    pd.DataFrame(rows).to_csv(OUT/'data_audit.csv',index=False)
    print(json.dumps(rows,ensure_ascii=False),flush=True)
def weekly_bootstrap(trades, start, end, repetitions=5000, seed=42):
    """UTC Monday buckets, including every calendar week in the interval."""
    start=pd.Timestamp(start, tz='UTC'); end=pd.Timestamp(end, tz='UTC')
    first=start.normalize()-pd.Timedelta(days=start.weekday())
    weeks=pd.date_range(first,end-pd.Timedelta(nanoseconds=1),freq='7D')
    values=pd.Series(0.0,index=weeks)
    if len(trades):
        t=pd.to_datetime(trades.exit_time,utc=True)
        sel=(t>=start)&(t<end)
        t=t[sel]; r=trades.loc[sel,'r_multiple'].astype(float)
        w=t.dt.normalize()-pd.to_timedelta(t.dt.weekday,unit='D')
        sums=pd.Series(r.to_numpy(),index=w).groupby(level=0).sum()
        values=values.add(sums,fill_value=0).reindex(weeks,fill_value=0)
    rng=np.random.default_rng(seed); a=values.to_numpy(); means=[]
    for _ in range(repetitions): means.append(float(rng.choice(a,size=len(a),replace=True).mean()))
    return {'weeks':len(a),'zero_trade_or_net_zero_weeks':int((a==0).sum()),'mean_r_per_week':float(a.mean()),'ci95':np.quantile(means,[.025,.975]).tolist(),'seed':seed,'repetitions':repetitions}

def source_hashes():
    import hashlib
    return {name:hashlib.sha256((ROOT/'pa_engine'/'price_action'/name).read_bytes()).hexdigest() for name in ('__init__.py','config.py','execution.py','features.py','strategy.py','types.py','selftest.py')}

def experiments():
    from dataclasses import asdict, replace
    import traceback
    from pa_engine.price_action import PAConfig, run
    start_hashes=source_hashes()
    (OUT/(REV+'source_start.json')).write_text(json.dumps(start_hashes,indent=2),encoding='utf-8')
    base=PAConfig()
    # Fixed cash risk, rather than changing risk as equity changes.
    base=replace(base,execution=replace(base.execution,initial_equity=1000000000.0,risk_cash=100.0))
    configs={'default':base}
    for name in base.strategy.enabled_setups:
        configs['without_'+name]=replace(base,strategy=replace(base.strategy,enabled_setups=tuple(x for x in base.strategy.enabled_setups if x!=name)))
    for field,values in {'strong_body':(.55,.65),'breakout_atr':(.08,.12)}.items():
        for value in values:
            configs[f'{field}_{value}']=replace(base,strategy=replace(base.strategy,**{field:value}))
    frozen={'split_utc':{'train':['2009-01-01','2021-01-01'],'validation':['2021-01-01','2024-01-01'],'test':['2024-01-01','2027-01-01']},'configs':{k:asdict(v) for k,v in configs.items()},'note':'Retrospective splits, all historical data previously inspected, not blind. No test-based selection.'}
    (OUT/(REV+'frozen_experiments.json')).write_text(json.dumps(frozen,indent=2),encoding='utf-8')
    summaries=[]
    for symbol in ('XAUUSD','EURUSD','XAGUSD'):
        try: frame=load_bars(symbol)
        except Exception as e:
            summaries.append({'symbol':symbol,'error':repr(e)}); continue
        # Cross-symbol transfer uses frozen default only; stress costs for each.
        cases=configs.items() if symbol=='XAUUSD' else [('default',base)]
        for name,config in cases:
            for cost in (('raw','floor1','floor2') if name=='default' else ('floor1',)):
                label=f'{REV}{symbol}_{name}_{cost}'
                try:
                    f=frame.copy()
                    # XAU uses legacy CostParams.default_spread=0.20. Others use retrospective positive median, not broker quotes.
                    positive=f.loc[f.spread>0,'spread']
                    floor=0.20 if symbol=='XAUUSD' else (float(positive.median()) if len(positive) else load_spec(symbol).point)
                    if cost!='raw': f['spread']=f.spread.clip(lower=floor)*(2 if cost=='floor2' else 1)
                    train=f.loc[f.index < pd.Timestamp('2021-01-01',tz='UTC')]
                    prev=train.close.shift(1)
                    tr=pd.concat([train.high-train.low,(train.high-prev).abs(),(train.low-prev).abs()],axis=1).max(axis=1)
                    slip=float(tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().median()*.02)
                    actual=replace(config,execution=replace(config.execution,slippage=slip*(2 if cost=='floor2' else 1) if cost!='raw' else 0.0))
                    result=run(f,actual,close_at_end=True)
                    trades=result.trades.copy(); trades.to_csv(OUT/(label+'_trades.csv'),index=False)
                    for split,(start,end) in {'full':['2009-01-01','2027-01-01'],**frozen['split_utc']}.items():
                        times=pd.to_datetime(trades.exit_time,utc=True)
                        mask=(times>=pd.Timestamp(start,tz='UTC'))&(times<pd.Timestamp(end,tz='UTC'))
                        t=trades.loc[mask]; r=t.r_multiple.astype(float)
                        covered_start=max(pd.Timestamp(start,tz='UTC'),frame.index.min())
                        covered_end=min(pd.Timestamp(end,tz='UTC'),frame.index.max()+pd.Timedelta(minutes=15))
                        bootstrap=weekly_bootstrap(t,covered_start.tz_localize(None),covered_end.tz_localize(None)) if covered_start<covered_end else None
                        equity=r.cumsum(); maxdd=float((equity-equity.cummax().clip(lower=0)).min()) if len(r) else 0.0
                        gross_win=float(r[r>0].sum()); gross_loss=float(-r[r<0].sum())
                        row={'max_drawdown_r':maxdd,'profit_factor':gross_win/gross_loss if gross_loss else None,'symbol':symbol,'candidate':name,'cost_scenario':cost,'spread_floor_price':floor,'slippage_price_per_fill':slip*(2 if cost=='floor2' else 1) if cost!='raw' else 0.0,'split':split,'coverage_start':str(covered_start),'coverage_end_exclusive':str(covered_end),'trades':len(t),'sum_r':float(r.sum()),'mean_r':float(r.mean()) if len(r) else None,'win_rate':float((r>0).mean()) if len(r) else None,'bootstrap':bootstrap}
                        summaries.append(row)
                    if len(trades):
                        t=trades.copy(); t['year']=pd.to_datetime(t.exit_time,utc=True).dt.year
                        t.groupby(['year','setup']).r_multiple.agg(['count','sum','mean']).to_csv(OUT/(label+'_year_setup.csv'))
                    print(label,len(trades),flush=True)
                except Exception:
                    error=traceback.format_exc(); summaries.append({'symbol':symbol,'candidate':name,'cost_multiplier':cost,'error':error})
                    print(label,error,flush=True)
                (OUT/(REV+'experiment_results.json')).write_text(json.dumps(summaries,indent=2,default=str),encoding='utf-8')
    pd.json_normalize(summaries).to_csv(OUT/(REV+'experiment_results.csv'),index=False)
    end_hashes=source_hashes()
    (OUT/(REV+'source_end.json')).write_text(json.dumps({'hashes':end_hashes,'matches_start':end_hashes==start_hashes},indent=2),encoding='utf-8')

def compound_splits():
    from dataclasses import replace
    from pa_engine.price_action import PAConfig
    from pa_engine.price_action.features import build_features
    from pa_engine.price_action.strategy import generate
    from pa_engine.price_action.execution import execute
    start_hashes=source_hashes()
    (OUT/(REV+'compound_source_start.json')).write_text(json.dumps(start_hashes,indent=2),encoding='utf-8')
    f=load_bars('XAUUSD'); f['spread']=f.spread.clip(lower=.20)
    train=f.loc[f.index < pd.Timestamp('2021-01-01',tz='UTC')]; prev=train.close.shift(1)
    tr=pd.concat([train.high-train.low,(train.high-prev).abs(),(train.low-prev).abs()],axis=1).max(axis=1)
    slip=float(tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().median()*.02)
    cfg=PAConfig(); cfg=replace(cfg,execution=replace(cfg.execution,initial_equity=10000,risk_fraction=.01,risk_cash=None,slippage=slip))
    features=build_features(f,cfg.features); signals,states,journal=generate(features,cfg.strategy)
    outputs={}
    for name,start,end in [('continuous','2009-01-01','2027-01-01'),('train','2009-01-01','2021-01-01'),('validation','2021-01-01','2024-01-01'),('test','2024-01-01','2027-01-01')]:
        end_time=pd.Timestamp(end,tz='UTC'); start_time=pd.Timestamp(start,tz='UTC')
        ff=features.loc[features.index<end_time]
        ss=signals.loc[(signals.time>=start_time)&(signals.time<end_time)].copy()
        trades,_,summary=execute(ff,ss,cfg,close_at_end=True)
        trades.to_csv(OUT/(REV+'compound_'+name+'_trades.csv'),index=False)
        outputs[name]={'trades':len(trades),'final_equity':summary['final_equity'],'sum_r':float(trades.r_multiple.sum()),'slippage':slip}
        print(name,outputs[name],flush=True)
        (OUT/(REV+'compound_splits.json')).write_text(json.dumps(outputs,indent=2),encoding='utf-8')
    end_hashes=source_hashes()
    (OUT/(REV+'compound_source_end.json')).write_text(json.dumps({'hashes':end_hashes,'matches_start':end_hashes==start_hashes},indent=2),encoding='utf-8')

def video_experiment(multiplier=2):
    import hashlib
    from dataclasses import replace,asdict
    from pa_engine.price_action import PAConfig
    from pa_engine.price_action.video_entries import run_video_entries, VideoEntryConfig
    from pa_engine.data.store import load_spec
    names=('video_entries.py','__init__.py','config.py','features.py','types.py','execution.py','strategy.py')
    def hashes(): return {n:hashlib.sha256((ROOT/'pa_engine'/'price_action'/n).read_bytes()).hexdigest() for n in names}
    prefix='video_v2_single_' if multiplier==1 else 'video_v2_double_'
    first=hashes(); (OUT/(prefix+'source_start.json')).write_text(json.dumps(first,indent=2),encoding='utf-8')
    f=load_bars('XAUUSD'); f['spread']=f.spread.clip(lower=.20) * multiplier
    train=f.loc[f.index<pd.Timestamp('2021-01-01',tz='UTC')]; prev=train.close.shift(1)
    tr=pd.concat([train.high-train.low,(train.high-prev).abs(),(train.low-prev).abs()],axis=1).max(axis=1)
    slip=float(tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().median()*.02)
    vc=VideoEntryConfig(tick_size=load_spec('XAUUSD').tick_size,bar_duration='15min')
    base=PAConfig(); outputs=[]
    for name,e in [('fixed',replace(base.execution,initial_equity=1e9,risk_cash=100,slippage=multiplier*slip)),('compound',replace(base.execution,initial_equity=10000,risk_fraction=.01,risk_cash=None,slippage=multiplier*slip))]:
        config=replace(base,execution=e)
        result=run_video_entries(f,config,video_config=vc,close_at_end=True)
        t=result.trades; t.to_csv(OUT/(prefix+name+'_trades.csv'),index=False)
        for split,start,end in [('full','2009-01-01','2027-01-01'),('train','2009-01-01','2021-01-01'),('validation','2021-01-01','2024-01-01'),('test','2024-01-01','2027-01-01')]:
            dt=pd.to_datetime(t.exit_time,utc=True); ss=t.loc[(dt>=pd.Timestamp(start,tz='UTC'))&(dt<pd.Timestamp(end,tz='UTC'))]; r=ss.r_multiple.astype(float)
            eq=r.cumsum(); gross_loss=-r[r<0].sum()
            lo=max(pd.Timestamp(start,tz='UTC'),f.index.min()).tz_localize(None); hi=min(pd.Timestamp(end,tz='UTC'),f.index.max()+pd.Timedelta(minutes=15)).tz_localize(None)
            outputs.append(dict(mode=name,split=split,trades=len(ss),sum_r=float(r.sum()),mean_r=float(r.mean()) if len(r) else None,max_drawdown_r=float((eq-eq.cummax().clip(lower=0)).min()) if len(r) else 0,profit_factor=float(r[r>0].sum()/gross_loss) if gross_loss else None,final_equity=result.summary['final_equity'] if split=='full' else None,bootstrap=weekly_bootstrap(ss,lo,hi),slippage=multiplier*slip,spread_floor=.2*multiplier,tick=vc.tick_size))
        if len(t):
            tt=t.copy(); tt['year']=pd.to_datetime(tt.exit_time,utc=True).dt.year
            tt.groupby(['year','setup']).r_multiple.agg(['count','sum','mean']).to_csv(OUT/(prefix+name+'_year_setup.csv'))
        (OUT/(prefix+'results.json')).write_text(json.dumps(outputs,indent=2),encoding='utf-8')
        print(name,len(t),result.summary['final_equity'],flush=True)
    end=hashes(); (OUT/(prefix+'source_end.json')).write_text(json.dumps({'hashes':end,'matches_start':end==first},indent=2),encoding='utf-8')

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('--experiments',action='store_true'); p.add_argument('--compound',action='store_true'); p.add_argument('--video',action='store_true'); p.add_argument('--video-one',action='store_true'); args=p.parse_args()
    if args.experiments: experiments()
    elif args.compound: compound_splits()
    elif args.video: video_experiment()
    elif args.video_one: video_experiment(1)
    else: audit()
