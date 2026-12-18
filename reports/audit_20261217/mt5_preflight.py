"""Read-only deployment preflight. Never sends orders or changes terminal settings."""
import datetime as dt
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import MetaTrader5 as mt5
from pa_engine.data.server_time import server_ms_to_utc_ms

if not mt5.initialize():
    raise SystemExit("MT5 initialize failed " + repr(mt5.last_error()))
try:
    terminal=mt5.terminal_info()
    account=mt5.account_info()
    orders=mt5.orders_get()
    positions=mt5.positions_get()
    if terminal is None or account is None or orders is None or positions is None:
        raise SystemExit("Incomplete MT5 preflight " + repr(mt5.last_error()))
    rates=mt5.copy_rates_from_pos("XAUUSD",mt5.TIMEFRAME_M15,0,3)
    out={"ts":int(time.time()*1000),"terminal":{k:getattr(terminal,k,None) for k in ("connected","trade_allowed","tradeapi_disabled","path")},
         "account":{k:getattr(account,k,None) for k in ("login","server","currency","equity","margin_mode","trade_allowed","trade_expert")},
         "orders":[{k:getattr(o,k,None) for k in ("ticket","symbol","magic","comment","type","volume_initial","volume_current","price_open","sl","tp")} for o in orders],
         "positions":[{k:getattr(o,k,None) for k in ("ticket","symbol","magic","comment","type","volume","price_open","sl","tp")} for o in positions],
         "rates_server_times":[] if rates is None else [int(x) for x in rates["time"]]}
    print(json.dumps(out,ensure_ascii=True,indent=2))
finally:
    mt5.shutdown()
