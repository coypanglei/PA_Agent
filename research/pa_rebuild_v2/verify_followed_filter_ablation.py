from pathlib import Path
import json,hashlib
import pandas as pd
H=Path(__file__).resolve().parent;ROOT=H.parents[1]
folders=['followed_candidates_full','followed_candidates_early','followed_candidates_late','followed_candidates_stress','candidate_filter_ablation_full','filter_leave_one_out_full']
checks=[];data={}
for name in folders:
 d=H/name;s=json.loads((d/'summary.json').read_text());assert s['source_unchanged']
 hashes=json.loads((d/'source_start.json').read_text());assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
 for r in s['runs']:
  t=pd.read_csv(d/f"mask_{r['mask']}_trades.csv");assert len(t)==r['n'] and abs(t.r.sum()-r['sum_r'])<1e-9
  if 'strategy_filters' in r:
   expected=0 if 'without_six' in r['mode'] else (5 if '_without_' in r['mode'] else 6)
   assert len(r['strategy_filters'])==expected
 data[name]=s['runs'];checks.append(dict(folder=name,arms=len(s['runs']),source_files=len(hashes),hashes_verified=True,csv_verified=True))
base=pd.read_csv(H/'candidate_filter_ablation_full/mask_0_trades.csv');old=pd.read_csv(H/'legacy_pa_rule_matrix_final6_010/legacy_v064_trades.csv');m=base.merge(old,on='trade_id');assert len(m)==1051 and (m.r_x-m.r_y).abs().max()<1e-12
new=pd.read_csv(H/'candidate_filter_ablation_full/mask_1_trades.csv');bi=set(base.trade_id);ni=set(new.trade_id)
m=base.merge(new,on='trade_id',suffixes=('_old','_new'))
paired=dict(common=len(bi&ni),removed=len(bi-ni),added=len(ni-bi),removed_r=float(base[base.trade_id.isin(bi-ni)].r.sum()),added_r=float(new[new.trade_id.isin(ni-bi)].r.sum()),common_r_delta=float((m.r_new-m.r_old).sum()))
result=dict(checks=checks,baseline_exact=True,paired=paired,data=data)
(H/'followed_filter_ablation_verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
lines=['# 新增突破跟随后收回候选与过滤器消融','','## 范围与当前结论','','原v064 Engine/SimBroker与M1，点差主口径0.1、原账户日损/总风险/并发、时段、止损几何、TP1/runner、追踪与重入保留。新候选在原failed_breakout输出之后追加，经原scan的regime/always-in准入和可选六过滤器。','', '新增候选当前有历史收益提升，前后两段与0.2压力的总R方向一致。但边界来自收回时当前可见zone回看历史，合并与ATR宽度可能变化，尚未通过突破起点冻结边界的验证，不能宣称完整PA语义、未见行情盈利或上线结论。','','## 候选与六过滤器四组对照','','|模式|过滤器数|成交|总R|现金模拟净利|平仓回撤%|','|---|---:|---:|---:|---:|---:|']
for r in data['candidate_filter_ablation_full']:
 lines.append('|{}|{}|{}|{:.6f}|{:.2f}|{:.2f}|'.format(r['mode'],len(r['strategy_filters']),r['n'],r['sum_r'],r['cash']['net_profit'],r['cash']['max_dd_pct']))
lines+=['','## 逐条移除过滤器','','每臂只从传给原Engine的过滤器列表中移除一个回调。RegimeSwitch.__call__直接通过；ATR和H1门内部有独立RegimeSwitch实例，所以移除该回调没有关闭内部牛市逻辑，不能称完整关闭状态切换。DowntrendWideLongFilter移除同时改变拒单与宽止损处理，属于规则组消融。','','|移除回调|候选|成交|总R|现金模拟净利|平仓回撤%|','|---|---|---:|---:|---:|---:|']
for r in data['filter_leave_one_out_full']:
 kind,omitted=r['mode'].split('_without_',1)
 lines.append('|{}|{}|{}|{:.6f}|{:.2f}|{:.2f}|'.format(omitted,kind,r['n'],r['sum_r'],r['cash']['net_profit'],r['cash']['max_dd_pct']))
lines+=['','## 保留六过滤器的固定规则复验','','|范围|候选|成交|总R|现金模拟净利|平仓回撤%|','|---|---|---:|---:|---:|---:|']
for name in folders[:4]:
 for r in data[name][:2]:
  lines.append('|{}|{}|{}|{:.6f}|{:.2f}|{:.2f}|'.format(name,r['mode'],r['n'],r['sum_r'],r['cash']['net_profit'],r['cash']['max_dd_pct']))
lines+=['','## 逐笔与覆盖','','新增定义记录5350条可构造Signal候选；取消收回棒颜色限制为5352条，最终两臂成交相同。另有665条被旧make_signal止损几何拒绝。候选账本位于六链前，不能将其条数当挂单数。', '',json.dumps(paired,ensure_ascii=False),'','现有五项候选契约测试覆盖连续三阶段、单次外侧不足、旧事件隔离、边界出生及初始内侧条件。原候选在扫描输出层保留，账户并发/资金路径仍会改变后续交易，不能用新增交易直接加回基线推演。','','## 局限与下一步','','本次只关闭六条策略过滤器回调，仍保留setup原生regime/side/always-in、止损和账户风险；不是完全无约束价格形态。现金模块按实际sim_lots整笔平仓汇总，缺少完整持仓浮亏和融资费。原当前M15 ATR追踪问题沿用旧口径。所有历史反复查看，尚无盲测。','','审查中的首根外侧close却不越影线疑点，在合法OHLC下不成立；真正未解决的是用当前合并zone几何回溯历史episode。下一步固定突破前已知边界，保持其价格与身份到收回或8棒失效。收益阈值不按本结果调参。']
(H/'PA_FOLLOWED_FILTER_ABLATION.md').write_text(chr(10).join(lines)+chr(10),encoding='utf-8')
print(json.dumps(dict(checks=checks,paired=paired),indent=2))
