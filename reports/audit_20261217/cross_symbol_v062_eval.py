"""Cross-symbol evaluation of the unmodified v062 rule book. Read-only offline research."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pandas as pd
from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, symbol_spec
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.report import summarize
from pa_engine.llm.bundle import build_llm

symbols=["XAUUSD","XAGUSD","BTCUSD","EURUSD","GBPUSD","USDJPY","GER40","NAS100","US30","US500"]
start=int(pd.Timestamp("2021-01-01",tz="UTC").timestamp()*1000)
end=int(pd.Timestamp("2026-12-01",tz="UTC").timestamp()*1000)
out={}
for s in symbols:
    try:
        p=with_overrides(load_params("v062"),{"symbol":s})
        ds=DataSet.load(s,use_m1=True)
        f=ds.features(p); b=build_llm(p)
        res=run_backtest(p,ds.bars,start_ms=start,end_ms=end,m1=ds.m1,features=f,filters=b.filters,tp1_hook=b.tp1_hook,spec=symbol_spec(s),equity=3975,compound=True)
        q=summarize(res); t=res.trades.copy()
        out[s]={"n":q["overall"]["n"],"win":q["overall"]["win_rate"],"exp":q["overall"]["expectancy_r"],"total_r":q["overall"]["total_r"],"dd_r":q["overall"]["max_dd_r"],"placed":res.placed,"m1_cov":round(res.m1_coverage,4),
                 "by_year":{} if not len(t) else {str(y):{"n":int(g.size),"r":round(float(g.r.sum()),2)} for y,g in t.groupby(pd.to_datetime(t.entry_ts,unit="ms",utc=True).dt.year)}}
    except Exception as e:
        out[s]={"error":str(e)}
print(json.dumps(out,indent=2))
