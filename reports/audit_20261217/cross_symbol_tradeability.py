"""Cross-symbol market suitability diagnostic. Descriptive only, no strategy changes or live calls."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
from pa_engine.data.store import load_df, load_spec
from pa_engine.data.quality import check_bars

ROOT=Path(__file__).resolve().parents[2]
symbols=[p.name.split("_")[0] for p in (ROOT/"data"/"history").glob("*_M15.parquet")]
# Unique names and common comparison eras
rows=[]
for symbol in sorted(set(symbols)):
    try:
        d=load_df(symbol,"M15")
        if len(d)<1000: continue
        ts=pd.to_datetime(d.ts,unit="ms",utc=True)
        close=d.close.to_numpy(float); high=d.high.to_numpy(float); low=d.low.to_numpy(float)
        ret=np.diff(np.log(np.maximum(close,1e-12)))
        atr14=pd.Series(np.maximum(high[1:]-low[1:],np.maximum(abs(high[1:]-close[:-1]),abs(low[1:]-close[:-1])))).rolling(14).mean().to_numpy()
        # descriptive trend persistence and rotation. Positive lag-1 return autocorrelation suggests persistence.
        def era(lo,hi):
            mask=(ts>=pd.Timestamp(lo,tz="UTC"))&(ts<pd.Timestamp(hi,tz="UTC"))
            idx=np.flatnonzero(mask.to_numpy())
            if len(idx)<500:return None
            j0=max(1,idx[0]); j1=idx[-1]
            rr=ret[j0-1:j1]
            atr=atr14[j0-1:j1]
            cc=close[j0:j1+1]
            # 20 bar directional efficiency, 20 bar autocorrelation, normalized range
            path=np.abs(np.diff(np.log(np.maximum(cc,1e-12))))
            net=np.abs(np.log(cc[-1]/cc[0]))
            eff=float(net/(path.sum()+1e-12))
            ac=float(np.corrcoef(rr[:-1],rr[1:])[0,1]) if len(rr)>20 and np.std(rr)>0 else np.nan
            medatr=float(np.nanmedian(atr/np.maximum(cc,1e-12)))
            return {"bars":int(len(idx)),"atr_pct":round(medatr*100,4),"ret_ac1":round(ac,4),"eff20ish":round(eff,4),"ann_vol":round(float(np.std(rr)*np.sqrt(96*252))*100,2),"total_logret":round(float(np.log(cc[-1]/cc[0])),4)}
        q=check_bars(d,900000)
        spec=load_spec(symbol)
        rows.append({"symbol":symbol,"bars":len(d),"first":str(ts.iloc[0]),"last":str(ts.iloc[-1]),"spread_median":q.get("spread_median"),"unexpected_gaps":q.get("unexpected_gaps"),"point":spec.point,"contract":spec.contract_size,"train_2021_23":era("2021-01-01","2024-01-01"),"recent_2024_26":era("2024-01-01","2026-12-17")})
    except Exception as e:
        rows.append({"symbol":symbol,"error":str(e)})
print(json.dumps({"symbols":rows,"interpretation":{"ret_ac1":"positive persistence, negative mean reversion","eff20ish":"near 0 range/rotation, near 1 directional","atr_pct":"price-normalized movement scale","limits":"descriptive features do not prove strategy profitability or broker tradability"}},ensure_ascii=True,indent=2,default=str))
