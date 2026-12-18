"""Read-only MT5 symbol/history availability probe. Never sends an order."""
import datetime as dt
import json
import re
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import MetaTrader5 as mt5

if not mt5.initialize():
    raise SystemExit("initialize failed: " + repr(mt5.last_error()))
try:
    all_symbols = [s.name for s in (mt5.symbols_get() or ())]
    candidates = [n for n in all_symbols if re.search(r"(XAUUSD|XAGUSD|BTCUSD|EURUSD|GBPUSD|USDJPY|GER40|DAX40|DE40|NAS100|USTEC|US100|US30|DJ30|US500|SPX500)", n, re.I)]
    out = {"all_count": len(all_symbols), "candidates": candidates[:80], "ranges": {}}
    for name in candidates[:80]:
        mt5.symbol_select(name, True)
        rows = {}
        for tf_label, tf_const in (("M15", mt5.TIMEFRAME_M15), ("M1", mt5.TIMEFRAME_M1)):
            for label, count in (("deep", 100000), ("recent", 1000)):
                rates = mt5.copy_rates_from_pos(name, tf_const, 0, count)
                if rates is not None and len(rates):
                    rows[f"{tf_label}_{label}"] = {
                        "bars": int(len(rates)),
                        "first": dt.datetime.utcfromtimestamp(int(rates[0]["time"])).isoformat(),
                        "last": dt.datetime.utcfromtimestamp(int(rates[-1]["time"])).isoformat(),
                    }
                else:
                    rows[f"{tf_label}_{label}"] = {"bars": 0, "last_error": mt5.last_error()}
        out["ranges"][name] = rows
    print(json.dumps(out, ensure_ascii=True, indent=2, default=str))
finally:
    mt5.shutdown()
