"""Fetch legal 99,999-bar MT5 M15 windows for candidate symbols, read-only analysis store."""
import json
from pathlib import Path
import sys, shutil
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import MetaTrader5 as mt5
from pa_engine.data.mt5_history import rates_to_df
from pa_engine.data.store import HISTORY_DIR, bars_path, load_df, merge_save, save_spec, COLUMNS

SYMBOLS = ["XAUUSD","XAGUSD","BTCUSD","EURUSD","GBPUSD","USDJPY","GER40","NAS100","US30","US500"]
if not mt5.initialize():
    raise SystemExit("initialize failed " + repr(mt5.last_error()))
out={}
try:
    for name in SYMBOLS:
        mt5.symbol_select(name, True)
        info=mt5.symbol_info(name)
        if info is None:
            out[name]={"ok":False,"error":"no symbol info"}
            continue
        # Only back up the analysis store, never live engine state.
        p=bars_path(name,"M15")
        if p.exists():
            bak=HISTORY_DIR/f"{name}_M15.parquet.bak_before_mt5_history_{__import__('datetime').datetime.now().strftime('%Y%m%d')}"
            if not bak.exists(): shutil.copy2(p,bak)
        rates=mt5.copy_rates_from_pos(name, mt5.TIMEFRAME_M15, 0, 99999)
        if rates is None:
            out[name]={"ok":False,"error":mt5.last_error()}
            continue
        df=rates_to_df(rates, float(info.point))
        merged=merge_save(df,name,"M15")
        out[name]={"ok":True,"fetched":len(df),"stored":len(merged),"first":str(__import__('datetime').datetime.fromtimestamp(int(merged.ts.min())/1000,__import__('datetime').timezone.utc)),"last":str(__import__('datetime').datetime.fromtimestamp(int(merged.ts.max())/1000,__import__('datetime').timezone.utc))}
finally:
    mt5.shutdown()
print(json.dumps(out,ensure_ascii=True,indent=2))
