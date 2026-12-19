"""Research-only original-engine comparison for PA semantic rules.

Baseline is the unchanged v064 run_backtest. The semantic arm adds legacy overlay
labels/space gate and pending premise/space recheck in-process, then uses the
same Engine, SimBroker, M1, account, TP1/runner, trailing and reentry logic.
"""
import sys, json, argparse, hashlib, time
from pathlib import Path
import pandas as pd
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
from pa_engine.config import load_params
from pa_engine.data.store import load_frame, try_load_frame, load_spec
from pa_engine.core.types import BarFrame
from pa_engine.features.compute import compute_features
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import MoneyConfig, simulate_money, money_metrics
from common_candidates import build_statefree_filters
from legacy_pa_overlay import build_legacy_pa_filter, spread_points_to_capped_price
from legacy_semantic_overlay import LegacySemanticConfig, LegacySemanticFilter, semantic_engine_hooks

def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('--start',required=True);ap.add_argument('--end',required=True)
 ap.add_argument('--out',required=True);ap.add_argument('--m1',action='store_true')
 ap.add_argument('--pilot-bars',type=int,default=0);ap.add_argument('--spread-cap',type=float,default=.10)
 a=ap.parse_args();out=Path(a.out)
 if out.exists():raise SystemExit('output path must not exist')
 p=load_params(ROOT/'config/engine/params/v064.json');p.llm.veto=p.llm.context=p.llm.tp1='off'
 end=int(pd.Timestamp(a.end,tz='UTC').timestamp()*1000);begin=int(pd.Timestamp(a.start,tz='UTC').timestamp()*1000)
 bars=load_frame(p.symbol,p.timeframe,end_ms=end);m1=try_load_frame(p.symbol,'M1',end_ms=end) if a.m1 else None
 if a.pilot_bars:
  end_idx=bars.index_at_or_after(end);begin=int(bars.ts[max(0,end_idx-a.pilot_bars)])
 if begin>=end:raise ValueError('empty interval')
 f=compute_features(bars,p.features,p.regime)
 frame=pd.DataFrame({'open':bars.open,'high':bars.high,'low':bars.low,'close':bars.close},index=pd.to_datetime(bars.ts,unit='ms',utc=True))
 _,obs=build_legacy_pa_filter(frame)
 from dataclasses import replace
 import numpy as np
 def normalized(x):
  return replace(x,spread=spread_points_to_capped_price(x.spread,point=.01,cap=a.spread_cap))
 bars=normalized(bars);m1=None if m1 is None else normalized(m1)
 p.costs.default_spread=a.spread_cap;p.costs.spread_add=0.
 spec=load_spec(p.symbol);initial_equity=4000.;cash_cfg=MoneyConfig(start_equity=initial_equity,risk_pct=p.risk.risk_pct,tp1_frac=p.exits.tp1_frac,max_overshoot=p.risk.max_risk_overshoot_ratio,commission_per_lot=0.,compound=True,leverage=100.)
 runs={};ledgers={}
 for name,mode in [('legacy_v064','baseline'),('legacy_v064_plus_semantics','semantic')]:
  arm_p=load_params(ROOT/'config/engine/params/v064.json');arm_p.llm.veto=arm_p.llm.context=arm_p.llm.tp1='off';arm_p.costs.default_spread=a.spread_cap;arm_p.costs.spread_add=0.
  filters=build_statefree_filters(arm_p)
  if mode=='semantic':
   cfg=LegacySemanticConfig(gate_space=True,recheck_pending=True,recheck_space=True,min_space_atr=.5,point=.01)
   gate=LegacySemanticFilter(obs,cfg);filters.append(gate);ledger=[]
  else:gate=None;ledger=[]
  with semantic_engine_hooks(obs,cfg,ledger) if mode=='semantic' else _null():
   res=run_backtest(arm_p,bars,start_ms=begin,end_ms=end,m1=m1,features=f,filters=filters,keep_events=True,spec=spec,equity=initial_equity,compound=True)
  runs[name]={'placed':res.placed,'blocked':dict(res.blocked),'vetoed':dict(res.vetoed),'seconds':res.seconds,'m1_coverage':res.m1_coverage,'atr_trailing_mode':'original_current_m15','params_sha':arm_p.sha()}
  if gate is not None:ledgers[name]=list(gate.ledger)+list(ledger)
  t=res.trades.copy(deep=True);arm_cash=MoneyConfig(start_equity=initial_equity,risk_pct=p.risk.risk_pct,tp1_frac=p.exits.tp1_frac,max_overshoot=p.risk.max_risk_overshoot_ratio,commission_per_lot=0.,compound=True,leverage=100.)
  cash=simulate_money(t,spec,arm_cash);cs=money_metrics(cash,arm_cash,max((end-begin)/(7*86400000),1.0))
  runs[name]['summary']={'n':len(t),'sum_r':float(t.r.sum()) if len(t) else 0.,'mean_r':float(t.r.mean()) if len(t) else None,'win_rate':float((t.r>0).mean()) if len(t) else None}
  runs[name]['cash_metrics']={'start_equity':initial_equity,'end_equity':cs['end_equity'],'net_profit':cs['net_profit'],'return_pct':cs['return_pct'],'max_dd_pct':cs['max_dd_pct'],'trades_sized':cs['trades'],'avg_risk_pct':cs['avg_risk_pct']}
  runs[name]['trades']=t.to_dict('records')
  if len(t):runs[name]['yearly']={str(y):{'n':len(q),'sum_r':float(q.r.sum())} for y,q in t.groupby(pd.to_datetime(t.exit_ts,unit='ms',utc=True).dt.year)}
 source=[ROOT/'config/engine/params/v064.json',ROOT/'pa_engine/engine/core.py',ROOT/'pa_engine/backtest/runner.py',ROOT/'pa_engine/exec/sim_broker.py',ROOT/'pa_engine/exec/rules.py',ROOT/'pa_engine/features/compute.py',HERE/'legacy_semantic_overlay.py',HERE/'legacy_pa_overlay.py',HERE/'run_legacy_semantic.py']
 hashes={str(x.relative_to(ROOT)):hashlib.sha256(x.read_bytes()).hexdigest() for x in source}
 payload={'label':a.out,'start_ms':begin,'end_ms':end,'evaluation_bars':int(((bars.ts>=begin)&(bars.ts<end)).sum()),'m1_rows':0 if m1 is None else len(m1),'semantic_policy':{'gate_space':True,'recheck_pending':True,'recheck_space':True,'min_space_atr':.5,'point':.01,'entry_kind':'explicit setup labels; pullback vs breakout retained','space_entry_basis':'expected fill including spread/slippage','production_files_unchanged':True},'source_sha256':hashes,'runs':runs}
 out.mkdir(parents=True)
 (out/'summary.json').write_text(json.dumps(payload,indent=2,default=str),encoding='utf-8')
 for name,led in ledgers.items():
  (out/(name+'_pa_semantic_ledger.jsonl')).write_text('\n'.join(json.dumps(x,ensure_ascii=False,default=str) for x in led),encoding='utf-8')
 for name,run in runs.items():pd.DataFrame(run['trades']).to_csv(out/(name+'_trades.csv'),index=False)
 print(json.dumps({n:v['summary'] for n,v in runs.items()},indent=2))

from contextlib import contextmanager
@contextmanager
def _null():yield
if __name__=='__main__':main()
