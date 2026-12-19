from pathlib import Path
import json,hashlib
import pandas as pd
H=Path(__file__).resolve().parent;ROOT=H.parents[1]
checks=[];lines=['## 冻结源码复验补充','','本次补齐观察层全部Python源码哈希，保持原规则阈值，重新运行全历史、早段、晚段及0.2压力。0.1仍为主口径，0.2仅为压力。','','|范围|规则|成交|总R|现金模拟净利|平仓回撤%|','|---|---|---:|---:|---:|---:|']
for label in ('full_frozen','early','late','stress'):
 d=H/('structural_range_round2_'+label)
 s=json.loads((d/'summary.json').read_text());assert s['source_unchanged']
 hashes=json.loads((d/'source_start.json').read_text())
 assert any('price_action' in p and p.endswith('context.py') for p in hashes)
 assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
 assert len(s['runs'])==4
 for r in s['runs']:
  t=pd.read_csv(d/('mask_'+str(r['mask'])+'_trades.csv'))
  assert len(t)==r['n'] and abs(t.r.sum()-r['sum_r'])<1e-9
  lines.append('|{}|{}|{}|{:.6f}|{:.2f}|{:.2f}|'.format(label,r['mode'],r['n'],r['sum_r'],r['cash']['net_profit'],r['cash']['max_dd_pct']))
 checks.append(dict(label=label,source_files=len(hashes),arms=4,hashes_verified=True,csv_sums_verified=True))
 if label=='full_frozen':
  old=H/'structural_range_full_010'
  for r in s['runs']:
   filename='mask_'+str(r['mask'])+'_trades.csv'
   a=pd.read_csv(d/filename);b=pd.read_csv(old/filename)
   assert set(a.trade_id)==set(b.trade_id)
   m=a.merge(b,on='trade_id');assert (m.r_x-m.r_y).abs().max()<1e-12
lines.extend(['','两段各自重置4000账户并保留历史预热。规则在早晚两段均减少总R，0.2压力也未改善总R。较低回撤只在部分臂出现，收益与风险没有一致优势。冻结全历史逐笔trade_id及R与上一轮结果一致。','', '此前“未做分段、压力及观察层哈希”的状态由本补充更新。旧输出仍保留历史记录。规则定义与覆盖边界保持不变，完整PA突破接受/跟随过程及原生H1/H2仍未验证。'])
p=H/'PA_DEFINITION_ROUND2.md';text=p.read_text(encoding='utf-8');heading='## 冻结源码复验补充'
if heading in text:text=text[:text.index(heading)].rstrip()
p.write_text(text+chr(10)+chr(10)+chr(10).join(lines)+chr(10),encoding='utf-8')
(H/'structural_range_round2_verification.json').write_text(json.dumps(dict(checks=checks,full_repeat_exact=True),indent=2),encoding='utf-8')
print(json.dumps(checks,indent=2))
