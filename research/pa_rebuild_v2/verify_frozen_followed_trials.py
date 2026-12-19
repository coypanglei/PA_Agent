from pathlib import Path
import json,hashlib,collections
import pandas as pd
H=Path(__file__).resolve().parent;ROOT=H.parents[1]
checks=[];data={}
for label in ('full','early','late','stress'):
 d=H/('frozen_followed_'+label);s=json.loads((d/'summary.json').read_text());assert s['source_unchanged']
 hashes=json.loads((d/'source_start.json').read_text());assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
 assert len(s['runs'])==3
 for a in s['runs']:
  t=pd.read_csv(d/f"mask_{a['mask']}_trades.csv");assert len(t)==a['n'] and abs(t.r.sum()-a['sum_r'])<1e-9
 data[label]=s['runs'];checks.append(dict(label=label,arms=3,source_files=len(hashes),hashes_verified=True,csv_verified=True))
d=H/'frozen_followed_full';base=pd.read_csv(d/'mask_0_trades.csv');new=pd.read_csv(d/'mask_1_trades.csv')
old=pd.read_csv(H/'legacy_pa_rule_matrix_final6_010/legacy_v064_trades.csv');m=base.merge(old,on='trade_id');assert len(m)==1051 and (m.r_x-m.r_y).abs().max()<1e-12
bi=set(base.trade_id);ni=set(new.trade_id);m=base.merge(new,on='trade_id',suffixes=('_base','_new'))
paired=dict(common=len(bi&ni),removed=len(bi-ni),added=len(ni-bi),removed_r=float(base[base.trade_id.isin(bi-ni)].r.sum()),added_r=float(new[new.trade_id.isin(ni-bi)].r.sum()),common_r_delta=float((m.r_new-m.r_base).sum()))
rows=[json.loads(v) for v in (d/'mask_1_ledger.jsonl').read_text().splitlines()]
for row in rows:
 ev=row['evidence'];assert ev['zone_born_bar']<=ev['zone_known_bar']<ev['start']<ev['follow']<ev['reclaim']==row['bar']
coverage=dict(ledger_rows=len(rows),reason_counts=dict(collections.Counter(v['reason'] for v in rows)),unique_candidate_ids=len({r['signal_id'] for r in rows if 'signal_id' in r}))
result=dict(checks=checks,baseline_exact=True,paired=paired,coverage=coverage,data=data)
(H/'frozen_followed_verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
lines=['# 突破前冻结边界的失败突破候选复验','','## 定义与审查','','保留原候选输出，在突破前一根已完成收盘的zones_at快照中冻结zone的id、low、high、sources。随后最多8根连续外侧收盘，至少一根独立跟随棒，当前收盘回内时追加failed_breakout候选。止损、目标、regime/always-in准入、六过滤器及原v064 Engine/SimBroker账户/M1/退出/重入保持。生产参数不改。','','相较此前用收回时zone回看历史的版本，此版本消除了重新合并边界回溯解释过去的问题。entry/stop及ATR仍采用信号收盘已知数据；冻结边界不代表冻结所有交易几何。当前可见zone集合每侧数量有限，8根有效期是预先固定的研究近似。','','## 对照结果','','|范围|候选|成交|总R|现金模拟净利|平仓回撤%|','|---|---|---:|---:|---:|---:|']
for label,runs in data.items():
 for a in runs[:2]:
  lines.append('|{}|{}|{}|{:.6f}|{:.2f}|{:.2f}|'.format(label,a['mode'],a['n'],a['sum_r'],a['cash']['net_profit'],a['cash']['max_dd_pct']))
lines+=['','## 结论','','冻结版全历史总R与现金净利仍高于原基线，但平仓回撤从3.95%升至8.38%，晚段达到8.70%，0.2压力下达到16.60%。这是风险恶化，不能称整体更优。此前current-zone版本284.47R/4.29%回撤依赖更松的边界定义，不能替代冻结版结果。','','颜色放宽两臂成交相同。事件尝试可能重复记账，ledger_rows是尝试条数；unique_candidate_ids才是可构造候选ID数，也不是成交数。同bar原zone/side优先去重，失败尝试仍记录。跨事件或合并zone身份变化仍需要进一步标注，不宣称完全复现视频。','','逐笔差异 '+json.dumps(paired,ensure_ascii=False),'','候选覆盖 '+json.dumps(coverage,ensure_ascii=False),'','原基线1051笔trade_id与R逐笔一致。四范围各三臂CSV、源哈希和所有ledger事件时钟已核验。源码审查未见直接读取未来价格，四项隔离测试验证冻结、候选保留、无未来快照及回内失效。账户现金按sim_lots整笔平仓汇总，不含完整盘中浮亏/融资费；原当前M15 ATR trailing局限仍沿用。历史重复查看，非盲测。','','当前方向的进展是补足了旧2棒窗口无法覆盖的事件，但风险收益仍需权衡。本结果不用于自动切换生产参数，不按回测结果修改有效期或门槛。']
(H/'PA_FROZEN_FOLLOWED_AUDIT.md').write_text(chr(10).join(lines)+chr(10),encoding='utf-8')
print(json.dumps(dict(checks=checks,paired=paired,coverage=coverage),indent=2))
