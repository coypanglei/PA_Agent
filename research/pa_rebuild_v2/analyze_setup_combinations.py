"""Read-only analysis of exhaustive setup results, with a separate Chinese report."""
from pathlib import Path
import json,hashlib
import pandas as pd
import numpy as np
H=Path(__file__).resolve().parent
ROOT=H.parents[1]
folders={'full':'setup_combinations_full_010','early':'setup_combinations_early_010','late':'setup_combinations_late_010','stress':'setup_combinations_stress_020'}
data={k:json.loads((H/d/'summary.json').read_text()) for k,d in folders.items()}
lookup={k:{r['mask']:r for r in s['runs']} for k,s in data.items()}
checks=[]
for label,s in data.items():
    expected=set(range(1,32)) if label!='stress' else {12,13,14,15,31}
    assert set(lookup[label])==expected
    assert s['source_unchanged']
    hashes=json.loads((H/folders[label]/'source_start.json').read_text())
    assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
    for mask,r in lookup[label].items():
        t=pd.read_csv(H/folders[label]/f'mask_{mask}_trades.csv')
        assert len(t)==r['n'] and abs(t.r.sum()-r['sum_r'])<1e-8
    checks.append({'label':label,'combinations':len(expected),'csv_sums_verified':True,'source_hashes_verified':len(hashes)})
full=lookup['full'];base=full[12];best=max(full.values(),key=lambda r:r['cash']['net_profit'])
assert abs(base['sum_r']-254.8277522135068)<1e-9 and base['n']==1051
old=pd.read_csv(H/'legacy_pa_rule_matrix_final6_010/legacy_v064_trades.csv')
b=pd.read_csv(H/folders['full']/'mask_12_trades.csv')
n=pd.read_csv(H/folders['full']/f"mask_{best['mask']}_trades.csv")
assert set(old.trade_id)==set(b.trade_id)
m=old.merge(b,on='trade_id',suffixes=('_old','_new'))
assert (m.r_old-m.r_new).abs().max()<1e-12
bi=set(b.trade_id);ni=set(n.trade_id)
common=b.merge(n,on='trade_id',suffixes=('_base','_best'))
paired={'common':len(bi&ni),'removed':len(bi-ni),'added':len(ni-bi),
    'removed_r':float(b[b.trade_id.isin(bi-ni)].r.sum()),'added_r':float(n[n.trade_id.isin(ni-bi)].r.sum()),
    'common_r_delta':float((common.r_best-common.r_base).sum()),
    'common_changed':int(((common.r_best-common.r_base).abs()>1e-12).sum())}
# Paired non-overlapping UTC weeks, then moving-block bootstrap over differences.
start=pd.Timestamp(data['full']['start_ms'],unit='ms',tz='UTC');end=pd.Timestamp(data['full']['end_ms'],unit='ms',tz='UTC')
weeks=np.arange(int(np.ceil((end-start).total_seconds()/(7*86400))))
def weekly(t):
    ix=((pd.to_datetime(t.exit_ts,unit='ms',utc=True)-start).dt.total_seconds()//(7*86400)).astype(int)
    return t.r.groupby(ix).sum().reindex(weeks,fill_value=0.).to_numpy()
diff=weekly(n)-weekly(b);rng=np.random.default_rng(42);block=8;values=[]
for rep in range(3000):
    starts=rng.integers(0,len(diff),size=int(np.ceil(len(diff)/block)))
    indices=np.concatenate([(np.arange(block)+v)%len(diff) for v in starts])[:len(diff)]
    values.append(float(diff[indices].mean()))
ci=np.quantile(values,[.025,.975]).tolist()
paired['weekly_mean_delta_r']=float(diff.mean());paired['block8_ci95']=ci
paired['bootstrap_repetitions']=3000;paired['seed']=42
pareto=[]
for r in full.values():
    if not any(o['cash']['net_profit']>=r['cash']['net_profit'] and o['cash']['max_dd_pct']<=r['cash']['max_dd_pct'] and (o['cash']['net_profit']>r['cash']['net_profit'] or o['cash']['max_dd_pct']<r['cash']['max_dd_pct']) for o in full.values()):pareto.append(r['mask'])
ranking=sorted(full.values(),key=lambda r:r['cash']['net_profit'],reverse=True)
lines=['# 原 v064 引擎全部原生 setup 组合比较','','## 实验范围','',
'原生注册表为 squeeze_breakout、trend_pullback、range_fade、failed_breakout、breakout_retest，穷举全部 31 个非空启用集合。每次从 v064 重新加载，只改 setup.enabled。原生扫描顺序、regime、always_in、2–3ATR止损、旧六过滤器、时段、TP1/runner、重入、多仓和账户风控沿用原设置。H1/周线名单只对原配置列出的 setup 生效。生产配置未写入。',
'', '0.1 是缺失/零点差填充值和价格上限，正点差原始 points×0.01。滑点保留 v064 的 0.02ATR，零佣金。初始资金4000，目标风险1%，复利，原 Engine/SimBroker 与 M1 执行。E19 额外研究适配器不属于这5个原生setup。当前排名未叠加上一轮语义包装。',
'','## 全历史排名（按现金模拟净利降序）','','|排名|mask|setup集合|成交|总R|净利|平仓回撤%|','|---:|---:|---|---:|---:|---:|---:|']
for j,r in enumerate(ranking,1):
    lines.append(f"|{j}|{r['mask']}|{' + '.join(r['setups'])}|{r['n']}|{r['sum_r']:.6f}|{r['cash']['net_profit']:.2f}|{r['cash']['max_dd_pct']:.2f}|")
lines+=['','## 主要候选的分段与压力','','|mask|早段R/净利/DD%|晚段R/净利/DD%|0.2压力R/净利/DD%|','|---:|---|---|---|']
for mask in [12,13,14,15,31]:
    cells=[]
    for label in ['early','late','stress']:
        r=lookup[label][mask];cells.append(f"{r['sum_r']:.4f} / {r['cash']['net_profit']:.2f} / {r['cash']['max_dd_pct']:.2f}")
    lines.append('|'+str(mask)+'|'+'|'.join(cells)+'|')
lines+=['','两段以2018-01-01 UTC分界，各自重新从4000起始，历史用于预热，不能把分段净利相加当连续复利。早段和晚段各自全部31组合已执行，0.2仅对mask12/13/14/15/31做候选压力复核。',
'','## 样本内领先组合与取舍','',
f"现金与总R的全历史第一是 mask {best['mask']}，比原mask12多 {best['sum_r']-base['sum_r']:.6f}R，现金多 {best['cash']['net_profit']-base['cash']['net_profit']:.2f}，回撤从 {base['cash']['max_dd_pct']:.2f}% 到 {best['cash']['max_dd_pct']:.2f}%。",'',
f"现金/平仓回撤的Pareto集合（按已显示的两位小数回撤）为 {pareto}。小成交数低风险组合可能位于前沿，不能因此称为实用最优。",'',
f"领先组合相对基线共同{paired['common']}笔，删除{paired['removed']}笔（旧R {paired['removed_r']:.6f}），新增{paired['added']}笔（R {paired['added_r']:.6f}），共同交易R变化合计{paired['common_r_delta']:.6f}。存在组合资金和并发路径影响，不能把组合提升解释成单setup的可加贡献。",'',
f"周配对差平均 {paired['weekly_mean_delta_r']:.6f}R/周，8周块重采样95%区间 [{ci[0]:.6f}, {ci[1]:.6f}]，3000次、种子42。该区间未校正31组合筛选效应，属于回顾性诊断。",'',
'## 逐年表现（基线、全历史第一、全开）','','|年|mask12总R|mask14总R|mask31总R|','|---|---:|---:|---:|']
for y in sorted(base['years']):lines.append('|'+y+'|'+'|'.join(f"{full[m]['years'].get(y,{}).get('r',0.):.4f}" for m in [12,14,31])+'|')
lines+=['','## 核验和限制','',
'31个全历史、31个早段、31个晚段、5个成本压力组合的逐笔CSV和源哈希全部核验。原mask12的trade_id和逐笔R与既有1051笔基线一致。3项配置测试确认仅启用开关变化、31集合唯一、配置实例隔离。',
'', '现金模块读取broker实际sim_lots，但按整笔退出汇总现金和保证金，是平仓序列近似。回撤不含持仓浮亏、融资费和逐tick路径。旧 SimBroker 当前M15 ATR trailing读取问题保持原执行口径，本次未修正。',
'', '所有历史都已多次查看。31组合选优有多重筛选偏差，历史第一不能证明未来最优。trend_pullback单项成交稀少，领先组合提升幅度很小且分段现金表现不一致。五项全开在这套冻结参数下未优于基线。',
'', '机器文件见 setup_combinations_full_010/summary.json、ranking.csv 及 mask_*_trades.csv，分段目录为setup_combinations_early_010、setup_combinations_late_010，压力目录为setup_combinations_stress_020。']
(H/'SETUP_COMBINATIONS.md').write_text(chr(10).join(lines)+chr(10),encoding='utf-8')
(H/'setup_combinations_verification.json').write_text(json.dumps({'checks':checks,'baseline_exact':True,'best_mask':best['mask'],'pareto_masks':pareto,'paired':paired},indent=2),encoding='utf-8')
print(json.dumps({'checks':checks,'best_mask':best['mask'],'pareto':pareto,'paired':paired},indent=2))
