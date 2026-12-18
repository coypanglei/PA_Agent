import json, sys, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    import pandas as pd
    from pa_engine.config import load_params, with_overrides
    from pa_engine.backtest.api import DataSet, symbol_spec
    from pa_engine.backtest.runner import run_backtest
    from pa_engine.backtest.report import summarize
    from pa_engine.llm.bundle import build_llm
    p=with_overrides(load_params("v062"),{"symbol":"BTCUSD"})
    ds=DataSet.load("BTCUSD", use_m1=True)
    print({"bars":len(ds.bars),"m1":0 if ds.m1 is None else len(ds.m1)}, flush=True)
    f=ds.features(p)
    b=build_llm(p)
    start=int(pd.Timestamp("2021-01-01",tz="UTC").timestamp()*1000)
    end=int(pd.Timestamp("2026-12-01",tz="UTC").timestamp()*1000)
    res=run_backtest(p,ds.bars,start_ms=start,end_ms=end,m1=ds.m1,features=f,filters=b.filters,tp1_hook=b.tp1_hook,spec=symbol_spec("BTCUSD"),equity=3975,compound=True)
    s=summarize(res)
    print(json.dumps({"n":s["overall"]["n"],"win":s["overall"]["win_rate"],"exp":s["overall"]["expectancy_r"],"total_r":s["overall"]["total_r"],"dd_r":s["overall"]["max_dd_r"],"placed":res.placed,"m1":res.m1_coverage},indent=2), flush=True)
except Exception:
    traceback.print_exc()
