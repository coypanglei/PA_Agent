"""Scale-aware cross-symbol screen; offline research only. Apply only relative/scale-safe adjustments."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pandas as pd
from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, symbol_spec
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.report import summarize
from pa_engine.llm.bundle import build_llm

start=int(pd.Timestamp("2021-01-01",tz="UTC").timestamp()*1000)
end=int(pd.Timestamp("2026-12-01",tz="UTC").timestamp()*1000)
cases={
 "EURUSD":{"costs.default_spread":0.00012,"atr_floor.min_atr":0.00030},
 "GBPUSD":{"costs.default_spread":0.00018,"atr_floor.min_atr":0.00030},
 "USDJPY":{"costs.default_spread":0.02,"atr_floor.min_atr":0.30},
 "GER40":{"costs.default_spread":1.0,"atr_floor.min_atr":30.0},
 "NAS100":{"costs.default_spread":1.0,"atr_floor.min_atr":40.0},
 "US30":{"costs.default_spread":1.5,"atr_floor.min_atr":40.0},
 "US500":{"costs.default_spread":0.5,"atr_floor.min_atr":10.0},
 "XAGUSD":{"costs.default_spread":0.02,"atr_floor.min_atr":0.08},
}
out={}
for s,ov in cases.items():
    try:
        p=with_overrides(load_params("v062"),{"symbol":s,**ov})
        ds=DataSet.load(s,use_m1=True); f=ds.features(p); b=build_llm(p)
        res=run_backtest(p,ds.bars,start_ms=start,end_ms=end,m1=ds.m1,features=f,filters=b.filters,tp1_hook=b.tp1_hook,spec=symbol_spec(s),equity=3975,compound=True)
        q=summarize(res)
        out[s]={"n":q["overall"]["n"],"win":q["overall"]["win_rate"],"exp":q["overall"]["expectancy_r"],"total_r":q["overall"]["total_r"],"dd_r":q["overall"]["max_dd_r"],"placed":res.placed,"m1_cov":round(res.m1_coverage,4)}
    except Exception as e: out[s]={"error":str(e)}
print(json.dumps(out,indent=2))
