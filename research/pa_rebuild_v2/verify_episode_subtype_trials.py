from pathlib import Path
import json,hashlib,collections
import pandas as pd
H=Path(__file__).resolve().parent;R=H.parents[1];D=H/'episode_subtype_full'
s=json.loads((D/'summary.json').read_text());assert s['source_unchanged']
hashes=json.loads((D/'source_start.json').read_text());assert all(hashlib.sha256((R/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
rows=[]
for a in s['runs']:
 t=pd.read_csv(D/f"mask_{a['mask']}_trades.csv");assert len(t)==a['n'] and abs(t.r.sum()-a['sum_r'])<1e-9
 rows.append(dict(mode=a['mode'],n=a['n'],r=a['sum_r'],cash=a['cash']['net_profit'],dd=a['cash']['max_dd_pct']))
ledger=[json.loads(v) for v in (D/'mask_0_ledger.jsonl').read_text().splitlines()]
counts=dict(collections.Counter(v['evidence']['category'] for v in ledger))
assert counts.get('followed_reclaim',0)==0
b=pd.read_csv(D/'mask_0_trades.csv');old=pd.read_csv(H/'legacy_pa_rule_matrix_final6_010/legacy_v064_trades.csv');m=b.merge(old,on='trade_id');assert len(m)==1051 and (m.r_x-m.r_y).abs().max()<1e-12
avoid=pd.read_csv(D/'mask_4_trades.csv');m=b.merge(avoid,on='trade_id');assert len(m)==1051 and (m.r_x-m.r_y).abs().max()<1e-12
out=dict(source_hashes_verified=len(hashes),baseline_exact=True,avoid_arm_exact=True,candidate_categories=counts,results=rows)
(H/'episode_subtype_verification.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps(out,indent=2))
