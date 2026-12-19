"""Run original v064 Engine+SimBroker with optional PA veto overlay."""
import sys, json, hashlib, argparse
from pathlib import Path
import pandas as pd
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT.parent/'_pydeps')]
import pa_engine.exec.rules as _legacy_rules
import pa_engine.engine.core as _legacy_engine
from pa_engine.price_action.video_entries import VideoEntryConfig, annotate_attempts
from pa_engine.config import load_params
from pa_engine.data.store import load_frame, try_load_frame, load_spec
from pa_engine.core.types import BarFrame
from pa_engine.features.compute import compute_features
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import MoneyConfig, simulate_money, money_metrics
from common_candidates import build_statefree_filters
from legacy_pa_overlay import build_legacy_pa_filter, spread_points_to_capped_price, LegacyPAPermissionFilter, PAOpportunityFilter, build_context as build_pa_context
from e19_legacy_adapter import adapt_e19_candidates
from e19_scan_wrapper_extension import make_e19_scan_wrapper, make_e19_native_scan_wrapper
from pa_engine.price_action.context import ContextConfig
from pa_engine.price_action.config import PAConfig,StrategyConfig

def lagged_tier_gap_scaled(ex, pos, features, execution_bar, original):
    """Shift both the ATR observation and its comparison-window endpoint."""
    if execution_bar <= 0:
        return _legacy_rules._tier_gap(ex, pos)
    return original(ex, pos, features, execution_bar - 1)

def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('--start',required=True); ap.add_argument('--end',required=True)
 ap.add_argument('--out',required=True); ap.add_argument('--m1',action='store_true')
 ap.add_argument('--pilot-bars',type=int,default=0)
 ap.add_argument('--atr-diagnostic', action='store_true')
 ap.add_argument('--spread-cap',type=float,default=.10)
 ap.add_argument('--rule-family',choices=['legacy','direction','structure_target','space_gate','phase_risk','range_midpoint_target','e19_second_entry','e19_second_entry_native','all'],default='legacy')
 a=ap.parse_args(); out=Path(a.out)
 if out.exists(): raise SystemExit('output path must not exist')
 p=load_params(ROOT/'config/engine/params/v064.json')
 p.llm.veto=p.llm.context=p.llm.tp1='off'
 end=int(pd.Timestamp(a.end,tz='UTC').timestamp()*1000)
 begin=int(pd.Timestamp(a.start,tz='UTC').timestamp()*1000)
 bars=load_frame(p.symbol,p.timeframe,end_ms=end)
 m1=try_load_frame(p.symbol,'M1',end_ms=end) if a.m1 else None
 if a.pilot_bars:
  end_idx=bars.index_at_or_after(end)
  begin=int(bars.ts[max(0,end_idx-a.pilot_bars)])
 if begin>=end: raise ValueError('empty evaluation interval')
 f=compute_features(bars,p.features,p.regime)
 frame=pd.DataFrame({'open':bars.open,'high':bars.high,'low':bars.low,'close':bars.close},index=pd.to_datetime(bars.ts,unit='ms',utc=True))
 overlay,obs=build_legacy_pa_filter(frame)
 base=build_statefree_filters(p)
 names=[type(x).__name__ for x in base]
 # Research cost policy: source spread is MT5 points, converted once to price.
 # Convert raw MT5 points once, fill missing/zero with .10 price, cap all quotes at .10.
 from dataclasses import replace
 import numpy as np
 def normalized(frame):
  s=spread_points_to_capped_price(frame.spread,point=.01,cap=a.spread_cap)
  return replace(frame,spread=s)
 bars=normalized(bars)
 m1=None if m1 is None else normalized(m1)
 p.costs.default_spread=a.spread_cap; p.costs.spread_add=0.
 # Keep v064 lagged-ATR slippage and account sizing policy fixed across arms.
 spec=load_spec(p.symbol); runs={}; veto_ledgers={}
 initial_equity=4000.0
 cash_cfg=MoneyConfig(start_equity=initial_equity,risk_pct=p.risk.risk_pct,tp1_frac=p.exits.tp1_frac,max_overshoot=p.risk.max_risk_overshoot_ratio,commission_per_lot=0.,compound=True,leverage=100.)

 def run_arm(name,mode,lagged_atr=False):
  arm_p=load_params(ROOT/'config/engine/params/v064.json')
  arm_p.llm.veto=arm_p.llm.context=arm_p.llm.tp1='off'
  arm_p.costs.default_spread=a.spread_cap;arm_p.costs.spread_add=0.

  filters=build_statefree_filters(arm_p);gate=None
  if mode=='direction_permission': gate=LegacyPAPermissionFilter(obs)
  elif mode in PAOpportunityFilter.MODES: gate=PAOpportunityFilter(obs,mode)
  if gate is not None: filters.append(gate)
  original=_legacy_rules.tier_gap_scaled
  old_scan=_legacy_engine.scan
  old_stop_cap=_legacy_engine.Engine._stop_cap_ok
  e19_audit=[]
  try:
   if lagged_atr:
    _legacy_rules.tier_gap_scaled=lambda ex,pos,features,i: lagged_tier_gap_scaled(ex,pos,features,i,original)
   if mode in ('e19_second_entry','e19_second_entry_native'):
    vcontext=build_pa_context(frame,ContextConfig())
    duration=pd.Timedelta(milliseconds=int(bars.tf_ms))
    ann=annotate_attempts(frame,context=vcontext,config=VideoEntryConfig(tick_size=float(bars.tick),bar_duration=duration,pa_config=PAConfig(strategy=StrategyConfig(enabled_setups=('second_entry',)))))
    arm_p.setups.trend_pullback.enabled=False
    if mode=='e19_second_entry_native':
     wrapped=make_e19_native_scan_wrapper(_legacy_engine.scan,ann,e19_audit,allowed_backgrounds=('breakout','narrow_channel','broad_channel'))
     def native_cap_ok(engine,sig,f,i):
      if (sig.meta or {}).get('pa_native_e19_geometry'):
       return True
      return old_stop_cap(engine,sig,f,i)
     _legacy_engine.Engine._stop_cap_ok=native_cap_ok
    else:
     wrapped=make_e19_scan_wrapper(_legacy_engine.scan,ann,vcontext,e19_audit,allowed_backgrounds=('breakout','narrow_channel','broad_channel'),legacy_regimes=('trend_up','trend_down','spike_up','spike_down'))
    _legacy_engine.scan=wrapped
   res=run_backtest(arm_p,bars,start_ms=begin,end_ms=end,m1=m1,features=f,filters=filters,keep_events=True,spec=spec,equity=cash_cfg.start_equity,compound=cash_cfg.compound)
  finally:
   _legacy_rules.tier_gap_scaled=original
   _legacy_engine.scan=old_scan
   _legacy_engine.Engine._stop_cap_ok=old_stop_cap
  runs[name]={'trades':res.trades.to_dict('records'),'placed':res.placed,'blocked':dict(res.blocked),'vetoed':dict(res.vetoed),'bars':res.bars,'seconds':res.seconds,'m1_coverage':res.m1_coverage,'atr_trailing_mode':'previous_closed_m15' if lagged_atr else 'original_current_m15','params_sha':arm_p.sha(),'initial_equity':cash_cfg.start_equity,'compound':cash_cfg.compound,'cash_config':{'start_equity':cash_cfg.start_equity,'risk_pct':cash_cfg.risk_pct,'tp1_frac':cash_cfg.tp1_frac,'max_overshoot':cash_cfg.max_overshoot,'commission_per_lot':cash_cfg.commission_per_lot,'compound':cash_cfg.compound,'leverage':cash_cfg.leverage}}
  if gate is not None: veto_ledgers[name]=list(gate.ledger if isinstance(gate,PAOpportunityFilter) else gate.veto_ledger)
  if mode in ('e19_second_entry','e19_second_entry_native'): veto_ledgers[name]=list(e19_audit)
 if a.atr_diagnostic:
  arms=[('legacy_v064_original_atr','none',False),('legacy_v064_plus_direction_original_atr','direction_permission',False),('legacy_v064_lagged_atr_diagnostic','none',True),('legacy_v064_plus_direction_lagged_atr_diagnostic','direction_permission',True)]
 elif a.rule_family=='e19_second_entry':
  arms=[('legacy_v064','none',False),('legacy_v064_plus_e19_second_entry','e19_second_entry',False)]
 elif a.rule_family=='e19_second_entry_native':
  arms=[('legacy_v064','none',False),('legacy_v064_plus_e19_second_entry_native','e19_second_entry_native',False)]
 elif a.rule_family=='all':
  arms=[('legacy_v064','none',False),('legacy_v064_plus_direction','direction_permission',False),('legacy_v064_plus_structure_target','structure_target',False),('legacy_v064_plus_space_gate','space_gate',False),('legacy_v064_plus_phase_risk','phase_risk',False),('legacy_v064_plus_range_midpoint_target','range_midpoint_target',False),('legacy_v064_plus_e19_second_entry','e19_second_entry',False)]
 else:
  mode='none' if a.rule_family=='legacy' else ('direction_permission' if a.rule_family=='direction' else a.rule_family)
  arms=[('legacy_v064' if mode=='none' else 'legacy_v064_plus_'+a.rule_family,mode,False)]
 for name,mode,lagged in arms: run_arm(name,mode,lagged)
 source=[ROOT/'config/engine/params/v064.json',ROOT/'pa_engine/engine/core.py',ROOT/'pa_engine/backtest/runner.py',ROOT/'pa_engine/exec/sim_broker.py',ROOT/'pa_engine/exec/rules.py',ROOT/'pa_engine/features/compute.py',HERE/'common_candidates.py',HERE/'legacy_pa_overlay.py',HERE/'run_legacy_pa_overlay.py',HERE/'e19_legacy_adapter.py',HERE/'e19_scan_wrapper_extension.py',ROOT/'pa_engine/price_action/video_entries.py',ROOT/'pa_engine/price_action/context.py',ROOT/'pa_engine/price_action/structural.py',ROOT/'pa_engine/price_action/structural_fast.py']
 hashes={str(x.relative_to(ROOT)):hashlib.sha256(x.read_bytes()).hexdigest() for x in source}
 for name,r in runs.items():
  t=pd.DataFrame(r.pop('trades')); years={}
  if len(t):
   arm_cash=MoneyConfig(**r['cash_config'])
   cash=simulate_money(t,spec,arm_cash)
   cash_summary=money_metrics(cash,arm_cash,max((end-begin)/(7*86400000),1.0))
   r['cash_metrics']={'start_equity':arm_cash.start_equity,'risk_pct_target':arm_cash.risk_pct,'leverage':arm_cash.leverage,'commission_per_lot':arm_cash.commission_per_lot,'end_equity':cash_summary['end_equity'],'net_profit':cash_summary['net_profit'],'return_pct':cash_summary['return_pct'],'max_dd_pct':cash_summary['max_dd_pct'],'trades_sized':cash_summary['trades'],'skipped_margin':cash_summary['skipped_margin'],'avg_risk_pct':cash_summary['avg_risk_pct']}
   for y,q in t.groupby(pd.to_datetime(t.exit_ts,unit='ms',utc=True).dt.year): years[str(y)]={'n':len(q),'sum_r':float(q.r.sum()),'mean_r':float(q.r.mean())}
  r['summary']={'n':len(t),'sum_r':float(t.r.sum()) if len(t) else 0.,'mean_r':float(t.r.mean()) if len(t) else None,'win_rate':float((t.r>0).mean()) if len(t) else None,'years':years}
  r['trades']=t.to_dict('records')
 out.mkdir(parents=True)
 payload={'start_ms':begin,'end_ms':end,'evaluation_bars':int(((bars.ts>=begin)&(bars.ts<end)).sum()),'m1_rows':0 if m1 is None else len(m1),'legacy_filters':names,'llm':{'veto':'off','context':'off','tp1':'off'},'cost_policy':{'source_spread_unit':'MT5 points','point':.01,'default_and_max_price':a.spread_cap,'missing_zero_fill':a.spread_cap,'slippage':'unchanged v064 lagged ATR multiple','atr_diagnostic':'the lagged variant changes only tier_gap_scaled ATR index i to i-1 in-process; other old intrabar/current-bar feature accesses remain unaudited','warning':'diagnostic variant is not a production patch or proof of full causality'},'source_sha256':hashes,'runs':runs,'context_counts':{str(k):int(v) for k,v in obs.background.value_counts().items()}}
 (out/'summary.json').write_text(json.dumps(payload,indent=2,default=str),encoding='utf-8')
 for arm,ledger in veto_ledgers.items():
  ledger_name = arm+'_pa_rule_decision_ledger.jsonl'
  with (out/ledger_name).open('w',encoding='utf-8') as fh:
   for row in ledger: fh.write(json.dumps(row,ensure_ascii=False,default=str)+'\n')
 for name,r in runs.items(): pd.DataFrame(r['trades']).to_csv(out/(name+'_trades.csv'),index=False)
 print(json.dumps({n:v['summary'] for n,v in runs.items()},indent=2))
if __name__=='__main__': main()
