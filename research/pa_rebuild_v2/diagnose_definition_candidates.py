"""Diagnose the nine incremental any-color candidates without replaying accounts."""
import sys,json,pathlib
H=pathlib.Path(__file__).resolve().parent;R=H.parents[1]
sys.path[:0]=[str(H),str(R),str(R.parent/'_pydeps')]
from pa_engine.config import load_params
from pa_engine.data.store import load_frame
from pa_engine.features.compute import compute_features
from pa_engine.setups.base import Ctx
from pa_engine.setups.library import SETUPS,scan
from common_candidates import build_statefree_filters
from pa_definition_trials import reclaim_scan
D=H/'pa_definition_trials_full_010'
a=[json.loads(x) for x in (D/'mask_1_ledger.jsonl').read_text().splitlines()]
b=[json.loads(x) for x in (D/'mask_2_ledger.jsonl').read_text().splitlines()]
old_ids={r['signal_id'] for r in a};extra=[r for r in b if r['signal_id'] not in old_ids]
p=load_params(R/'config/engine/params/v064.json');bars=load_frame(p.symbol,p.timeframe,end_ms=1796947200000)
f=compute_features(bars,p.features,p.regime);ctx=Ctx(bars=bars,f=f,p=p)
filters=build_statefree_filters(p);original=SETUPS['failed_breakout'];out=[]
try:
 SETUPS['failed_breakout']=lambda c,i:reclaim_scan(c,i,any_color=True)
 for row in extra:
  i=row['bar'];sid=row['signal_id'];sigs=scan(ctx,i);sig=next((s for s in sigs if s.id==sid),None)
  reason='setup_scan_rejected_or_output_limit' if sig is None else None
  if sig is not None:
   for flt in filters:
    reason=flt(sig,ctx,i)
    if reason:break
  out.append(dict(**row,disposition=reason or 'passed_filters_requires_account_or_fill_audit'))
finally:SETUPS['failed_breakout']=original
(D/'any_color_candidate_disposition.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
print(json.dumps(out,indent=2))
