import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pa_engine.backtest.api import DataSet, symbol_spec, money_config
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import simulate_money
from pa_engine.backtest.report import summarize
from pa_engine.config import load_params
from pa_engine.llm.bundle import build_llm

start = 1796901000000  # 2026-12-10 08:30 UTC, first bar after screening sample
end = 1797491700000 + 900000  # 2026-12-17 07:15 UTC + one bar
ds = DataSet.load("XAUUSD", use_m1=True)
spec = symbol_spec("XAUUSD")
out = {"window": {"start_ms": start, "end_ms": end}, "versions": {}}
for v in ("v062", "v063", "v064"):
    p = load_params(v)
    f = ds.features(p)
    bundle = build_llm(p)
    res = run_backtest(p, ds.bars, start_ms=start, end_ms=end, m1=ds.m1, features=f,
                       filters=bundle.filters, tp1_hook=bundle.tp1_hook, spec=spec,
                       equity=3975.0, compound=True)
    s = summarize(res)
    m = simulate_money(res.trades, spec, money_config(p, equity=3975.0))
    end_eq = float(m["equity_after"].iloc[-1]) if len(m) else 3975.0
    out["versions"][v] = {"n": s["overall"]["n"], "win_rate": s["overall"]["win_rate"],
        "expectancy_r": s["overall"]["expectancy_r"], "total_r": s["overall"]["total_r"],
        "max_dd_r": s["overall"]["max_dd_r"], "end_equity": round(end_eq, 2),
        "return_pct": round((end_eq/3975.0-1)*100, 2), "placed": res.placed,
        "m1_coverage": round(res.m1_coverage, 3),
        "trades": res.trades[["signal_id", "setup", "side", "entry_ts", "exit_ts", "r", "exit_reason"]].to_dict("records") if len(res.trades) else []}
print(json.dumps(out, ensure_ascii=True, indent=2))
