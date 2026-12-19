"""Risk attribution only. Does not tune or replay trading rules."""
from pathlib import Path
import sys,json
H=Path(__file__).resolve().parent;R=H.parents[1]
sys.path[:0]=[str(H),str(R),str(R.parent/'_pydeps')]
import numpy as np
import pandas as pd
from pa_engine.config import load_params
from pa_engine.data.store import load_spec
from pa_engine.backtest.money import MoneyConfig,simulate_money,money_metrics
p=load_params(R/'config/engine/params/v064.json');spec=load_spec(p.symbol)
cfg=MoneyConfig(start_equity=4000.,risk_pct=p.risk.risk_pct,tp1_frac=p.exits.tp1_frac,max_overshoot=p.risk.max_risk_overshoot_ratio,commission_per_lot=0.,compound=True,leverage=100.)
output={}
for label in ('full','early','late','stress'):
 d=H/('frozen_followed_'+label)
 b=pd.read_csv(d/'mask_0_trades.csv');n=pd.read_csv(d/'mask_1_trades.csv')
 base_ids=set(b.trade_id)
 led=[json.loads(x) for x in (d/'mask_1_ledger.jsonl').read_text().splitlines()]
 added_ids={v['signal_id'] for v in led if v['reason']=='candidate'}
 result={}
 for arm,t in [('baseline',b),('frozen',n)]:
  money=simulate_money(t,spec,cfg)
  legacy=money_metrics(money,cfg,1.)
  m=money.sort_values(['exit_ts','signal_id']).reset_index(drop=True)
  m=m[m.skipped==''].copy().reset_index(drop=True)
  eq=np.r_[4000.,4000.+m.pnl.cumsum().to_numpy()]
  peaks=np.maximum.accumulate(eq);dd=(peaks-eq)/peaks
  trough=int(dd.argmax());peak=int(np.argmax(eq[:trough+1]))
  segment=m.iloc[peak:trough].copy()
  def category(row):
   if row.trade_id in base_ids:return 'shared_baseline_trade'
   if row.signal_id in added_ids:return 'added_episode_initial'
   if int(row.reentry_n or 0)>0:return 'nonshared_reentry'
   return 'other_nonshared_initial'
  segment['category']=segment.apply(category,axis=1)
  groups={str(k):dict(n=len(q),pnl=float(q.pnl.sum()),r=float(q.r.sum()),mean_actual_risk_pct=float(q.risk_pct_actual.mean())) for k,q in segment.groupby('category')}
  yearly=t.assign(year=pd.to_datetime(t.exit_ts,unit='ms',utc=True).dt.year).groupby('year').r.agg(['count','sum']).to_dict('index')
  result[arm]=dict(legacy_reported_dd_pct=legacy['max_dd_pct'],legacy_max_dd_money=legacy['max_dd_money'],peak_equity=float(eq[peak]),trough_equity=float(eq[trough]),max_drawdown_pct=float(dd[trough]*100),
   peak_exit_utc='initial_equity' if peak==0 else str(pd.Timestamp(m.iloc[peak-1].exit_ts,unit='ms',tz='UTC')),
   trough_exit_utc=str(pd.Timestamp(m.iloc[trough-1].exit_ts,unit='ms',tz='UTC')),
   drawdown_interval_trade_count=len(segment),drawdown_interval_pnl=float(segment.pnl.sum()),groups=groups,
   yearly={str(k):dict(n=int(v['count']),r=float(v['sum'])) for k,v in yearly.items()})
  segment.to_csv(d/(arm+'_maxdd_attribution.csv'),index=False)
 expected=json.loads((d/'summary.json').read_text())['runs']
 for j,arm in [(0,'baseline'),(1,'frozen')]:
  assert abs(result[arm]['legacy_reported_dd_pct']-expected[j]['cash']['max_dd_pct'])<=.01
 output[label]=result
(H/'frozen_followed_risk_attribution.json').write_text(json.dumps(output,indent=2),encoding='utf-8')
lines=['# 冻结边界新增候选的风险归因','','本报告只做风险归因，没有修改参数或筛选新规则。旧money_metrics的max_dd_pct实际取最大金额回撤所在时点的百分比，并不直接求全序列最大百分比；本报告另外求全序列最大百分比，两个口径需区分。沿用旧money模块实际sim_lots的平仓现金序列，不含持仓浮亏。每个最大回撤区间均以该条现金序列独立寻找峰值和谷值，基线与新增臂的最大回撤期间可能不同。','','|范围|分支|峰值平仓时间UTC|谷值平仓时间UTC|回撤%|区间平仓笔数|区间净损益|','|---|---|---|---|---:|---:|---:|']
for label,arms in output.items():
 for arm,v in arms.items():lines.append('|{}|{}|{}|{}|{:.4f}|{}|{:.2f}|'.format(label,arm,v['peak_exit_utc'],v['trough_exit_utc'],v['max_drawdown_pct'],v['drawdown_interval_trade_count'],v['drawdown_interval_pnl']))
lines+=['','## 新增臂最大回撤区间的交易构成','','shared_baseline_trade表示trade_id与同范围原基线一致。added_episode_initial表示signal_id可追溯到新增事件候选。nonshared_reentry只是非共同的重入，不保证父单来自新增事件。现金分类描述本次路径，不能解释为独立因果贡献。','','|范围|类别|笔数|区间损益|区间R|平均实际风险%|','|---|---|---:|---:|---:|---:|']
for label,arms in output.items():
 for cat,v in arms['frozen']['groups'].items():lines.append('|{}|{}|{}|{:.2f}|{:.6f}|{:.3f}|'.format(label,cat,v['n'],v['pnl'],v['r'],v['mean_actual_risk_pct']))
lines+=['','## 全历史逐年R差异','','|年|基线R|冻结新增臂R|差值|','|---|---:|---:|---:|']
a=output['full']['baseline']['yearly'];b=output['full']['frozen']['yearly']
for year in sorted(set(a)|set(b)):
 x=a.get(year,{}).get('r',0);y=b.get(year,{}).get('r',0);lines.append('|{}|{:.6f}|{:.6f}|{:.6f}|'.format(year,x,y,y-x))
lines+=['','## 解读边界','','本次只能定位风险发生的时间和账面交易构成，无法凭一次回顾性路径证明去掉某个年份、某类新增单或降低仓位即可改善未来表现。全部区间归因输出在各frozen_followed_*目录的*_maxdd_attribution.csv。旧当前M15 ATR trailing限制、费用近似、zone集合截断及8棒事件有效期仍需与结果一起解读。']
(H/'PA_FROZEN_RISK_ATTRIBUTION.md').write_text(chr(10).join(lines)+chr(10),encoding='utf-8')
print(json.dumps({k:{a:{f:v[f] for f in ('max_drawdown_pct','peak_exit_utc','trough_exit_utc','drawdown_interval_trade_count','drawdown_interval_pnl','groups')} for a,v in z.items()} for k,z in output.items()},indent=2))
