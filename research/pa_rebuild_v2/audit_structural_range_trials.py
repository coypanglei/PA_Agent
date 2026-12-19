import pathlib,json,pandas as pd,collections
H=pathlib.Path('research/pa_rebuild_v2/structural_range_full_010')
s=json.loads((H/'summary.json').read_text());base=pd.read_csv(H/'mask_0_trades.csv')
for r in s['runs']:
 i=r['mask'];t=pd.read_csv(H/f'mask_{i}_trades.csv');ids=set(base.trade_id);new=set(t.trade_id)
 print(r['mode'],r['n'],r['sum_r'],r['cash']['net_profit'],r['cash']['max_dd_pct'])
 if i:
  rows=[json.loads(v) for v in (H/f'mask_{i}_ledger.jsonl').read_text().splitlines()]
  print('coverage',collections.Counter(v['reason'] for v in rows),'covered',sum(v['covered'] for v in rows),'total',len(rows))
  print('removed',len(ids-new),base[base.trade_id.isin(ids-new)].r.sum(),'added',len(new-ids),t[t.trade_id.isin(new-ids)].r.sum())
