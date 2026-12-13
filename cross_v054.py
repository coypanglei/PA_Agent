
import sys
sys.path.insert(0, ".")
import numpy as np
import pandas as pd

from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, money_config
from pa_engine.backtest.registry import period_bounds
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import simulate_money, money_metrics
from pa_engine.llm.bundle import build_llm
from pa_engine.data.store import load_spec

SYMS = ["XAUUSD", "BTCUSD", "US30", "NAS100", "US500", "GER40", "XAGUSD", "USDJPY", "EURUSD", "GBPUSD"]
SESS = {"asia": ("09:00", "16:00"), "us": ("21:00", "04:00")}
PERIOD = "2024-01-01..2026-12-10"
a_ms, b_ms = period_bounds(PERIOD)
EQ = 3975.0
print(f"{'symbol':<8}{'sess':<6}{'n':>5}{'totR':>9}{'exp':>7}{'win%':>6}{'maxDD':>8}{'ret%':>9}{'dd%':>7}   pre_be_trig (atr_med)", flush=True)

for sym in SYMS:
    try:
        ds = DataSet.load(sym, use_m1=True, timeframe="M15")
    except Exception as e:
        print(f"{sym:<8} SKIP load: {type(e).__name__}: {e}", flush=True); continue
    if len(ds.bars.ts) < 2000:
        print(f"{sym:<8} SKIP: only {len(ds.bars.ts)} M15 bars", flush=True); continue
    spec = load_spec(sym)
    base = with_overrides(load_params("v054"), {"symbol": sym})
    f = ds.features(base)
    mask = (ds.bars.ts >= a_ms) & (ds.bars.ts < b_ms)
    atr_med = float(np.nanmedian(f.atr[mask]))
    for sess, (s0, s1) in SESS.items():
        p = with_overrides(base, {"session.entry_start": s0, "session.entry_end": s1,
                                  "exits.pre_be_trigger": round(0.8 * atr_med, 6)})
        try:
            b = build_llm(p)
            res = run_backtest(p, ds.bars, start_ms=a_ms, end_ms=b_ms, m1=ds.m1, features=f,
                               filters=b.filters, tp1_hook=b.tp1_hook, spec=spec, equity=EQ, compound=True)
            tr = res.trades
            if tr is None or len(tr) == 0:
                print(f"{sym:<8}{sess:<6}{0:>5}  (no trades)   {0.8*atr_med:.4f} ({atr_med:.4f})", flush=True); continue
            r = tr["r"].to_numpy(float)
            eq = np.cumsum(r); dd = float((eq - np.maximum.accumulate(eq)).min())
            cfg = money_config(p, equity=EQ, commission_per_lot=0.0, leverage=100.0)
            m = simulate_money(tr, spec, cfg)
            weeks = max(1.0, (res.end_ms - res.start_ms) / (7 * 86400_000))
            mm = money_metrics(m, cfg, weeks)
            print(f"{sym:<8}{sess:<6}{len(r):>5}{r.sum():>9.1f}{r.mean():>7.3f}{(r>0).mean()*100:>6.1f}"
                  f"{dd:>8.2f}{mm['return_pct']:>9.1f}{mm['max_dd_pct']:>7.1f}   {0.8*atr_med:.4f} ({atr_med:.4f})", flush=True)
        except Exception as e:
            import traceback; traceback.print_exc()
            print(f"{sym:<8}{sess:<6} ERR {type(e).__name__}: {e}", flush=True)
