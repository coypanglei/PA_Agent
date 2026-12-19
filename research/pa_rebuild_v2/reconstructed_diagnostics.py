"""Post-run aggregation of existing frozen trade artifacts only."""
from pathlib import Path
import json
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent/'_pydeps')]
import pandas as pd
D = Path(__file__).resolve().parent/'reconstructed_full'
records = {}
tables = {}
for name in ('context_fixed', 'context_managed', 'context_managed_2x'):
    t = pd.read_csv(D/(name+'_trades.csv'))
    s = pd.read_csv(D/(name+'_signals.csv'), usecols=['signal_id','background'])
    t = t.merge(s, on='signal_id', validate='one_to_one')
    t['year'] = pd.to_datetime(t.exit_time, utc=True).dt.year
    tables[name] = t
    records[name] = {}
    for col in ('exit_reason','side','year','background'):
        a = t.groupby(col).r_multiple.agg(['count','sum','mean']).reset_index()
        a.to_csv(D/('reconstructed_'+name+'_'+col+'.csv'), index=False)
        records[name][col] = a.to_dict('records')
a, b = tables['context_fixed'], tables['context_managed']
common = a.merge(b, on='signal_id', suffixes=('_fixed','_managed'), validate='one_to_one')
aonly = a.loc[~a.signal_id.isin(b.signal_id)]
bonly = b.loc[~b.signal_id.isin(a.signal_id)]
matched = dict(common_count=len(common), fixed_only_count=len(aonly), managed_only_count=len(bonly),
    common_fixed_sum_r=float(common.r_multiple_fixed.sum()),
    common_managed_sum_r=float(common.r_multiple_managed.sum()),
    common_managed_minus_fixed_r=float((common.r_multiple_managed-common.r_multiple_fixed).sum()),
    fixed_only_sum_r=float(aonly.r_multiple.sum()), managed_only_sum_r=float(bonly.r_multiple.sum()),
    note='Descriptive matching only. Occupancy and exit paths differ, no causal paired treatment claim.')
common[['signal_id','entry_time_fixed','entry_time_managed','exit_time_fixed','exit_time_managed',
        'r_multiple_fixed','r_multiple_managed','exit_reason_fixed','exit_reason_managed']].to_csv(
    D/'reconstructed_matched_signals.csv',index=False)
records['matched'] = matched
(D/'reconstructed_diagnostics.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
print(json.dumps(records,indent=2))
