from pathlib import Path
import json,hashlib,collections
import pandas as pd
H=Path(__file__).resolve().parent;ROOT=H.parents[1]
checks=[];tables=[]
for label in ('full','early','late','stress'):
 d=H/('event_subtype_'+label);s=json.loads((d/'summary.json').read_text());assert s['source_unchanged']
 hashes=json.loads((d/'source_start.json').read_text());assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
 for r in s['runs']:
  t=pd.read_csv(d/f"mask_{r['mask']}_trades.csv");assert len(t)==r['n'] and abs(t.r.sum()-r['sum_r'])<1e-9
  tables.append(dict(label=label,mode=r['mode'],n=r['n'],r=r['sum_r'],net=r['cash']['net_profit'],dd=r['cash']['max_dd_pct']))
 checks.append(dict(label=label,arms=len(s['runs']),source_files=len(hashes),hashes_verified=True,csv_sums_verified=True))
d=H/'event_subtype_full';b=pd.read_csv(d/'mask_0_trades.csv');old=pd.read_csv(H/'legacy_pa_rule_matrix_final6_010/legacy_v064_trades.csv');m=b.merge(old,on='trade_id');assert len(m)==1051 and (m.r_x-m.r_y).abs().max()<1e-12
ledger=[json.loads(v) for v in (d/'mask_0_ledger.jsonl').read_text().splitlines()]
counts=collections.Counter(r['evidence']['category'] for r in ledger)
# Baseline trade assignment comes from signal_id for initial entries only.
lookup={r['signal_id']:r['evidence']['category'] for r in ledger}
b['event_category']=b.signal_id.map(lookup).fillna('unmapped_or_reentry')
contrib=b[b.setup=='failed_breakout'].groupby('event_category').r.agg(['count','sum','mean']).to_dict('index')
result=dict(checks=checks,baseline_exact=True,baseline_candidate_counts=dict(counts),baseline_failed_breakout_contribution=contrib,results=tables)
(H/'event_subtype_verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result,indent=2))
