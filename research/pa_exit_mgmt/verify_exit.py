"""Verify runs without touching results_exit.jsonl. Usage: python research/pa_exit_mgmt/verify_exit.py name ..."""
import json, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import importlib.util
spec = importlib.util.spec_from_file_location("run_exit", pathlib.Path(__file__).resolve().parent / "run_exit.py")
rx = importlib.util.module_from_spec(spec); spec.loader.exec_module(rx)
rx.OUT = pathlib.Path(__file__).resolve().parent / "verify_exit.jsonl"
from pa_engine.backtest.api import DataSet, backtest, money_config
from pa_engine.config import load_params

ds = DataSet.load("XAUUSD", use_m1=True, timeframe="M15")
for name in sys.argv[1:]:
    p = load_params(name)
    assert p.llm.context == "off" and p.llm.veto == "off" and p.llm.tp1 == "off"
    ex = p.exits
    print("SWITCHES", name, json.dumps({k: getattr(ex, k) for k in ("be_confirm_close", "time_stop_bars", "time_stop_min_r", "fbt_overrides", "pre_be", "pre_be_trigger", "pre_be_lock_r", "trail", "tp1_frac")}, ensure_ascii=False, default=str),
          "round50_risk_mult", p.risk.round50_risk_mult, flush=True)
    res, _, run_id = backtest(ds, p, rx.PERIOD, save=False, money=money_config(p, equity=rx.EQUITY))
    row = rx.evaluate(name, p, res.trades, {"run_id": run_id})
    a = row["all"]
    print("SUMMARY", name, "n", a["n"], "totR", a["tot"], "win", a["win"], "moneyR", row["w_all"]["tot"],
          "IS", row["w_IS"]["tot"], "OOS", row["w_OOS"]["tot"], "ret%", row["ret_pct"], "dd%", row["dd_pct"], flush=True)
