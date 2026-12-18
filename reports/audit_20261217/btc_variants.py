import json, sys, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import pandas as pd
from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, symbol_spec
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.report import summarize
from pa_engine.llm.bundle import build_llm

def run(p,label):
    ds=DataSet.load(p.symbol,use_m1=True); f=ds.features(p); b=build_llm(p)
    start=int(pd.Timestamp("2021-01-01",tz="UTC").timestamp()*1000); end=int(pd.Timestamp("2026-12-01",tz="UTC").timestamp()*1000)
    res=run_backtest(p,ds.bars,start_ms=start,end_ms=end,m1=ds.m1,features=f,filters=b.filters,tp1_hook=b.tp1_hook,spec=symbol_spec(p.symbol),equity=3975,compound=True)
    s=summarize(res); return {"label":label,"symbol":p.symbol,"n":s["overall"]["n"],"win":s["overall"]["win_rate"],"exp":s["overall"]["expectancy_r"],"total_r":s["overall"]["total_r"],"dd_r":s["overall"]["max_dd_r"],"placed":res.placed,"m1":round(res.m1_coverage,4)}
out=[]
p0=with_overrides(load_params("v062"),{"symbol":"BTCUSD"})
out.append(run(p0,"v062_rules_same_params"))
# Scale absolute price ATR floor and cost parameters to BTC (~10x gold quote; keep relative config otherwise)
p1=with_overrides(p0,{"atr_floor.min_atr":30,"costs.default_spread":1.0})
out.append(run(p1,"atr_floor_10x_spread_1"))
p2=with_overrides(p0,{"atr_floor.enabled":False,"costs.default_spread":1.0})
out.append(run(p2,"atr_floor_off"))
# Enable trend pullback and breakout retest for a trend book, still with BTC normal filters
p3=with_overrides(p0,{"setups.trend_pullback.enabled":True,"setups.breakout_retest.enabled":True,"atr_floor.min_atr":30,"costs.default_spread":1.0})
out.append(run(p3,"trend_setups_plus_reversal"))
# More permissive floor and no h1 alignment
p4=with_overrides(p0,{"atr_floor.min_atr":10,"h1_align.enabled":False,"vr_state.enabled":False,"costs.default_spread":1.0})
out.append(run(p4,"loose_screen"))
print(json.dumps(out,indent=2))
