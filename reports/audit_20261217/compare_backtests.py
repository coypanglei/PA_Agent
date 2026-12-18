"""Compare two saved backtest runs by signal_id."""
import json
from pathlib import Path
import pandas as pd

root=Path(__file__).resolve().parents[2]
base=root/"reports/backtest/20261217-101200_v062_2009-01-01_2026-12-16"
curr=root/"reports/backtest/20261217-150050_v062_2009-01-01_2026-12-16"
b=pd.read_parquet(base/"trades.parquet")
c=pd.read_parquet(curr/"trades.parquet")
cols=["signal_id","entry","exit_price","r","exit_reason","tp1_exit","runner_exit","sim_lots","sim_partial_lots","entry_ts","exit_ts"]
b=b[cols]; c=c[cols]
m=b.merge(c,on="signal_id",suffixes=("_base","_curr"),how="outer",indicator=True)
m["dr"]=m.r_curr-m.r_base
changed=m[m.dr.abs()>1e-9]
print(json.dumps({"base_n":len(b),"curr_n":len(c),"only_base":int((m._merge=="left_only").sum()),"only_curr":int((m._merge=="right_only").sum()),"changed":len(changed),"total_dr":round(float(m.dr.sum()),4),"mean_dr_changed":round(float(changed.dr.mean()),4) if len(changed) else 0,"exit_reason_changed":int((m.exit_reason_base!=m.exit_reason_curr).sum()),"entry_changed":int((m.entry_base!=m.entry_curr).sum()),"exit_price_changed":int((m.exit_price_base!=m.exit_price_curr).sum())},indent=2))
print("by exit pair (changed):")
print(changed.groupby(["exit_reason_base","exit_reason_curr"]).agg(n=("dr","size"),dr=("dr","sum"),mean=("dr","mean")).round(4).to_string())
print("by base exit:")
print(m.groupby("exit_reason_base").agg(n=("dr","size"),changed=("dr",lambda s:(s.abs()>1e-9).sum()),base_r=("r_base","sum"),curr_r=("r_curr","sum"),dr=("dr","sum")).round(3).to_string())
print("largest changes:")
print(changed.reindex(changed.dr.abs().sort_values(ascending=False).index)[["signal_id","entry_base","exit_reason_base","exit_reason_curr","exit_price_base","exit_price_curr","r_base","r_curr","dr","sim_lots_base","sim_lots_curr"]].head(15).round(3).to_string(index=False))
