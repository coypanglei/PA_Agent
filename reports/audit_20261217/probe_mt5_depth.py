"""Read-only MT5 history depth probe. No orders, no local data writes."""
import datetime as dt, json, re
import MetaTrader5 as mt5

def stats(rates):
    if rates is None or len(rates)==0: return None
    return {"bars":int(len(rates)),"first":dt.datetime.fromtimestamp(int(rates[0]["time"]),dt.timezone.utc).isoformat(),"last":dt.datetime.fromtimestamp(int(rates[-1]["time"]),dt.timezone.utc).isoformat()}

if not mt5.initialize():
    raise SystemExit("initialize failed " + repr(mt5.last_error()))
try:
    names=[s.name for s in (mt5.symbols_get() or ()) if re.search(r"^(XAUUSD|XAGUSD|BTCUSD|EURUSD|GBPUSD|USDJPY|GER40|NAS100|US30|US500)$",s.name)]
    out={"candidates":sorted(names),"ranges":{}}
    for name in sorted(names):
        mt5.symbol_select(name,True)
        rows={}
        for label,tf,pos in (("M15","TIMEFRAME_M15",0),("M15_next","TIMEFRAME_M15",99999),("M1","TIMEFRAME_M1",0),("M1_next","TIMEFRAME_M1",99999),("M1_next2","TIMEFRAME_M1",199998)):
            rates=mt5.copy_rates_from_pos(name,getattr(mt5,tf),pos,99999)
            rows[label]=stats(rates)
            if rates is None:
                rows[label]={"bars":0,"error":mt5.last_error()}
        out["ranges"][name]=rows
    print(json.dumps(out,ensure_ascii=True,indent=2,default=str))
finally:
    mt5.shutdown()
