import json,pathlib,hashlib,pandas as pd
H=pathlib.Path('research/pa_rebuild_v2')
for name in ('full','early','late'):
 d=H/('pa_definition_trials_'+name+'_010');s=json.loads((d/'summary.json').read_text());assert s['source_unchanged']
 hashes=json.loads((d/'source_start.json').read_text());bad=[p for p,v in hashes.items() if hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()!=v];assert not bad,bad
 for r in s['runs']:
  t=pd.read_csv(d/('mask_'+str(r['mask'])+'_trades.csv'));assert len(t)==r['n'];assert abs(t.r.sum()-r['sum_r'])<1e-9
 print(name,[(r['mode'],r['n'],r['sum_r'],r['cash']['net_profit'],r['cash']['max_dd_pct']) for r in s['runs']])
d=H/'pa_definition_trials_full_010'
a=[json.loads(x) for x in (d/'mask_1_ledger.jsonl').read_text().splitlines()];b=[json.loads(x) for x in (d/'mask_2_ledger.jsonl').read_text().splitlines()]
ids={r['signal_id'] for r in a};extra=[r for r in b if r['signal_id'] not in ids];print('extra candidates',extra)
x=pd.read_csv(d/'mask_1_trades.csv');y=pd.read_csv(d/'mask_2_trades.csv');print('same trades',x.equals(y))
old=pd.read_csv(H/'legacy_pa_rule_matrix_final6_010/legacy_v064_trades.csv');now=pd.read_csv(d/'mask_0_trades.csv');assert set(old.trade_id)==set(now.trade_id);m=old.merge(now,on='trade_id');assert (m.r_x-m.r_y).abs().max()<1e-12;print('baseline exact',len(now))
