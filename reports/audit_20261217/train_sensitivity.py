"""Training-only exit sensitivity on corrected engine; never saves parameters or uses validate/holdout."""
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pa_engine.backtest.api import DataSet, symbol_spec, money_config
from pa_engine.backtest.runner import run_backtest
from pa_engine.backtest.money import simulate_money
from pa_engine.backtest.report import summarize
from pa_engine.config import load_params, with_overrides
from pa_engine.llm.bundle import build_llm

p0 = load_params("v062")
ds = DataSet.load("XAUUSD", use_m1=True)
f = ds.features(p0)
spec = symbol_spec("XAUUSD")
start, end = 1609459200000, 1704067200000  # locked train: 2021-01..2023-12
cases = [
    ("v062_baseline", {}),
    ("scale_off", {"exits.trail_gap_atr_scale": 0}),
    ("trail_gap_0.80", {"exits.post_trail_gap": 0.80}),
    ("trail_gap_1.10", {"exits.post_trail_gap": 1.10}),
    ("tp2_gap_0.60", {"exits.post_trail_gap_tp2": 0.60}),
    ("tp2_gap_0.80", {"exits.post_trail_gap_tp2": 0.80}),
    ("tp1_frac_0.30", {"exits.tp1_frac": 0.30}),
    ("tp1_frac_0.40", {"exits.tp1_frac": 0.40}),
    ("max_bars_30", {"exits.max_bars_in_trade": 30}),
    ("max_bars_50", {"exits.max_bars_in_trade": 50}),
]
rows = []
for name, overrides in cases:
    p = with_overrides(p0, overrides)
    bundle = build_llm(p)
    res = run_backtest(p, ds.bars, start_ms=start, end_ms=end, m1=ds.m1, features=f,
                       filters=bundle.filters, tp1_hook=bundle.tp1_hook, spec=spec, equity=3975.0, compound=True)
    s = summarize(res)
    m = simulate_money(res.trades, spec, money_config(p, equity=3975.0))
    end_eq = float(m["equity_after"].iloc[-1]) if len(m) else 3975.0
    rows.append({"name": name, "n": s["overall"]["n"], "exp_r": s["overall"]["expectancy_r"],
                 "total_r": s["overall"]["total_r"], "max_dd_r": s["overall"]["max_dd_r"],
                 "win": s["overall"]["win_rate"], "end_equity": round(end_eq, 2),
                 "return_pct": round((end_eq / 3975.0 - 1) * 100, 2),
                 "placed": res.placed, "m1_coverage": round(res.m1_coverage, 3)})
print(json.dumps({"period": "locked train 2021-01..2023-12", "rows": rows}, ensure_ascii=True, indent=2))
