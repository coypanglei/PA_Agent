import json
from pathlib import Path
import pandas as pd

root=Path(__file__).resolve().parents[2]
on=pd.read_parquet(root/"reports/backtest/20261217-150050_v062_2009-01-01_2026-12-16/trades.parquet")
off=pd.read_parquet(root/"reports/backtest/20261217-155141_v062+exits.trail_gap_atr_scale=0_2009-01-01_2026-12-16/trades.parquet")
m=on[["signal_id","r","exit_reason","entry_ts"]].merge(off[["signal_id","r","exit_reason"]],on="signal_id",suffixes=("_on","_off"),how="outer",indicator=True)
m["dr"]=m.r_on-m.r_off
print(json.dumps({"only_on":int((m._merge=="left_only").sum()),"only_off":int((m._merge=="right_only").sum()),"changed":int((m.dr.abs()>1e-9).sum()),"total_dr":round(float(m.dr.sum()),4),"exit_changed":int((m.exit_reason_on!=m.exit_reason_off).sum()),"on_total":round(float(on.r.sum()),3),"off_total":round(float(off.r.sum()),3)},indent=2))
print(m[m.dr.abs()>1e-9].sort_values("dr",key=lambda s:s.abs(),ascending=False)[["signal_id","exit_reason_on","exit_reason_off","r_on","r_off","dr"]].head(15).round(3).to_string(index=False))
