"""PA 课程三条入场规则：离线完整回测网格。不连 MT5，只读本地 bars；LLM 必须关闭。
用法: python research/pa_course_rules/run_pa.py <group> [<group> ...]   (结果追加到 results_pa.jsonl)
       python research/pa_course_rules/run_pa.py --params v038_pa_xxx ...   (按参数文件跑并保存报告)"""
import json, sys, pathlib, time
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from pa_engine.backtest.api import DataSet, backtest, money_config, symbol_spec
from pa_engine.backtest.money import simulate_money
from pa_engine.config import load_params, with_overrides

PERIOD, EQUITY, SPLIT = "2021-01-01..2026-12-10", 3975.0, pd.Timestamp("2025-07-01", tz="UTC")
OUT = pathlib.Path(__file__).resolve().parent / "results_pa.jsonl"
PC = "pa_course."
RF_OFF = {"setups.range_fade.enabled": False, "setups.failed_breakout.enabled": False}
GROUPS = {
    "base": [("v038", {})],
    "1a": [("1a_fib_zone", {PC + "fib50_zones": True}),
           ("1a_wedge_zone", {PC + "wedge_zones": True}),
           ("1a_both_zone", {PC + "fib50_zones": True, PC + "wedge_zones": True}),
           ("1a_fib_bonus", {PC + "fib50_zones": True, PC + "loc_mode": "bonus"}),
           ("1a_wedge_bonus", {PC + "wedge_zones": True, PC + "loc_mode": "bonus"}),
           ("1a_both_bonus", {PC + "fib50_zones": True, PC + "wedge_zones": True, PC + "loc_mode": "bonus"})],
    "1b": [(f"1b_strict_s{s}_cp{cp}{'_tb3' if tb else ''}{'_rm1' if rm else ''}",
            {PC + "strict_ct": True, PC + "strict_slope_atr": s, PC + "strict_close_pos": cp, PC + "strict_body": 0.5,
             PC + "strict_trend_bars": tb, PC + "strict_range_mult": rm})
           for s, cp, tb, rm in ((0.05, 0.75, 0, 0), (0.05, 0.8, 0, 0), (0.1, 0.75, 0, 0), (0.1, 0.8, 0, 0),
                                 (0.05, 0.8, 3, 0), (0.05, 0.8, 0, 1.0))],
    "2a": [(f"2a_second_w{w}_n{n}_{sc}", {PC + "second_entry": True, PC + "second_window": w, PC + "second_near_atr": n,
                                          PC + "second_setups": ss})
           for w, n, sc, ss in ((8, 0.5, "both", ["range_fade", "failed_breakout"]), (8, 1.0, "both", ["range_fade", "failed_breakout"]),
                                (16, 0.5, "both", ["range_fade", "failed_breakout"]), (16, 1.0, "both", ["range_fade", "failed_breakout"]),
                                (12, 1.0, "rf", ["range_fade"]), (12, 1.0, "fb", ["failed_breakout"]))],
    "2b": [(f"2b_tp_alone_mc{mc}_ema{e}", {**RF_OFF, "setups.trend_pullback.enabled": True, "setups.trend_pullback.min_count": mc,
                                            "setups.trend_pullback.ema_touch_atr": e}) for mc in (1, 2) for e in (0.3, 0.6)]
          + [(f"2b_tp_add_mc{mc}_ema{e}", {"setups.trend_pullback.enabled": True, "setups.trend_pullback.min_count": mc,
                                            "setups.trend_pullback.ema_touch_atr": e}) for mc in (1, 2) for e in (0.3, 0.6)],
    "3a": [(f"3a_limit_ap{ap}_sl{sl}_th{th}", {PC + "rf_zone_limit": True, PC + "rl_approach_atr": ap, PC + "rl_sl_buffer_atr": sl,
                                               PC + "limit_through_ticks": th})
           for ap in (0.5, 1.0) for sl in (0.3, 0.8) for th in (0, 10)],
    "3b": [(f"3b_midbar_{x}", {PC + "midbar_filter": True, PC + "midbar_atr": x}) for x in (1.0, 1.5, 2.0)],
}

def st(r, ex):
    r = np.asarray(r, float)[np.argsort(np.asarray(ex), kind="stable")]
    if len(r) == 0:
        return dict(n=0, win=None, tot=0.0, exp=None, dd=0.0)
    eq = np.cumsum(r); dd = float(np.max(np.maximum.accumulate(np.concatenate(([0], eq)))[1:] - eq))
    return dict(n=len(r), win=round(float((r > 0).mean()), 4), tot=round(float(r.sum()), 3),
                exp=round(float(r.mean()), 4), dd=round(max(dd, 0), 3))

def evaluate(name, p, trades, extra=None):
    m = simulate_money(trades, symbol_spec(p.symbol), money_config(p, equity=EQUITY))
    m = m[m["skipped"].fillna("") == ""]
    ets = pd.to_datetime(m["entry_ts"], unit="ms", utc=True); isx = (ets < SPLIT).to_numpy()
    wr = (m["pnl"] / (m["equity_before"] * p.risk.risk_pct / 100.0)).to_numpy()
    eq = EQUITY + np.concatenate(([0.0], np.cumsum(m.sort_values("exit_ts")["pnl"].to_numpy(float))))
    peak = np.maximum.accumulate(eq); ddp = float(np.max((peak - eq) / peak) * 100)
    row = dict(name=name, all=st(m.r, m.exit_ts), IS=st(m.r[isx], m.exit_ts[isx]), OOS=st(m.r[~isx], m.exit_ts[~isx]),
               w_all=st(wr, m.exit_ts), w_IS=st(wr[isx], m.exit_ts[isx]), w_OOS=st(wr[~isx], m.exit_ts[~isx]),
               ret_pct=round((eq[-1] / EQUITY - 1) * 100, 2), dd_pct=round(ddp, 2),
               by_setup={k: st(g.r, g.exit_ts) for k, g in m.groupby("setup")})
    row.update(extra or {})
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with OUT.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row

if __name__ == "__main__":
    ds = DataSet.load("XAUUSD", use_m1=True, timeframe="M15")
    args = sys.argv[1:]
    if args and args[0] == "--params":
        for name in args[1:]:
            p = load_params(name)
            assert p.llm.context == "off" and p.llm.veto == "off" and p.llm.tp1 == "off"
            res, s, run_id = backtest(ds, p, PERIOD, money=money_config(p, equity=EQUITY))
            evaluate(name, p, res.trades, {"run_id": run_id, "vetoed": dict(res.vetoed), "blocked": dict(res.blocked)})
    else:
        base = load_params("v038")
        for g in args:
            for name, ov in GROUPS[g]:
                t0 = time.time()
                p = with_overrides(base, ov) if ov else base
                assert p.llm.context == "off" and p.llm.veto == "off" and p.llm.tp1 == "off"
                res, _, _ = backtest(ds, p, PERIOD, save=False, money=money_config(p, equity=EQUITY))
                evaluate(name, p, res.trades, {"group": g, "overrides": ov, "vetoed": dict(res.vetoed),
                                               "blocked": dict(res.blocked), "secs": round(time.time() - t0, 1)})
