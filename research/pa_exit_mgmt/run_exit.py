"""出场与持仓管理：离线完整回测网格。不连 MT5，只读本地 bars；LLM 必须关闭。
用法: python research/pa_exit_mgmt/run_exit.py <group> ...      (结果追加到 results_exit.jsonl)
      python research/pa_exit_mgmt/run_exit.py --params v038_ex_xxx ...   (按参数文件跑并保存报告)"""
import json, sys, pathlib, time
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from pa_engine.backtest.api import DataSet, backtest, money_config, symbol_spec
from pa_engine.backtest.money import simulate_money
from pa_engine.config import load_params, with_overrides

PERIOD, EQUITY, SPLIT = "2021-01-01..2026-12-10", 3975.0, pd.Timestamp("2025-07-01", tz="UTC")
HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "results_exit.jsonl"
E = "exits."
NR = {E + "post_trail_gap": 0.0, E + "post_trail_gap_tp2": None, E + "post_trail_gap_tp3": None}  # tick ratchet off after TP1
R50F30 = {"risk.round50_risk_mult": 1.5, E + "tp1_frac": 0.3}
FB = E + "fbt_overrides"
GROUPS = {
    "base": [("v038", {}), ("r50f30", R50F30)],
    # 1 pre_be (v038: price trigger $4 -> lock -0.3R)
    "pre": [("pre_off", {E + "pre_be": "off"})]
         + [(f"pre_px{t}_l{l}", {E + "pre_be_trigger": t, E + "pre_be_lock_r": l}) for t, l in
            ((3, -0.3), (5, -0.3), (6, -0.3), (8, -0.3), (4, -0.5), (4, 0.0), (4, -0.15))]
         + [(f"pre_r{t}_l{l}", {E + "pre_be": "r", E + "pre_be_trigger": t, E + "pre_be_lock_r": l}) for t, l in
            ((0.3, -0.5), (0.3, -0.3), (0.5, -0.5), (0.5, -0.3), (0.5, 0.0), (0.7, -0.5), (0.7, -0.3), (0.7, 0.0))]
         + [(f"pre_atr{t}_l{l}", {E + "pre_be": "atr", E + "pre_be_trigger": t, E + "pre_be_lock_r": l}) for t, l in
            ((0.7, -0.3), (1.0, -0.3), (1.0, 0.0))],
    # 2 BE after TP1. Note: with the tick ratchet on (post_trail_gap 0.8) the stop already jumps to best-0.8R >= +0.2R.
    "be": [("be_off0.1", {E + "be_offset_r": 0.1}), ("be_off0.2", {E + "be_offset_r": 0.2}),
           ("be_none", {E + "be_after_tp1": False}), ("be_confirm", {E + "be_confirm_close": True}),
           ("nr_be0", {**NR}), ("nr_be0.1", {**NR, E + "be_offset_r": 0.1}), ("nr_be0.2", {**NR, E + "be_offset_r": 0.2}),
           ("nr_confirm", {**NR, E + "be_confirm_close": True}), ("nr_confirm0.1", {**NR, E + "be_confirm_close": True, E + "be_offset_r": 0.1}),
           ("nr_swing_only", {**NR, E + "be_after_tp1": False}),
           ("nr_swing_only_b0.3", {**NR, E + "be_after_tp1": False, E + "trail_buffer_atr": 0.3})],
    # 3 trailing + runner target
    "trail": [(f"rt_gap{g}", {E + "post_trail_gap": g}) for g in (0.6, 1.0, 1.2)]
           + [("rt_notiers", {E + "post_trail_gap_tp2": None, E + "post_trail_gap_tp3": None}),
              ("rt_tiers_wide", {E + "post_trail_gap_tp2": 0.9, E + "post_trail_gap_tp3": 0.7})]
           + [("sw_none", {E + "trail": "none"}), ("sw_b0.3", {E + "trail_buffer_atr": 0.3}), ("sw_b0.5", {E + "trail_buffer_atr": 0.5})]
           + [(f"atr{m}", {E + "trail": "atr", E + "trail_atr_mult": m}) for m in (1.0, 1.5, 2.0, 3.0)]
           + [(f"nr_atr{m}", {**NR, E + "trail": "atr", E + "trail_atr_mult": m}) for m in (1.5, 2.0, 3.0)]
           + [(f"nr_swing_b{b}", {**NR, E + "trail_buffer_atr": b}) for b in (0.1, 0.3)]
           + [(f"tpr{t}", {E + "tp_remote_r": t}) for t in (2.0, 2.5, 4.0, 100.0)]
           + [(f"tpr{t}_gap1.0", {E + "tp_remote_r": t, E + "post_trail_gap": 1.0}) for t in (4.0, 100.0)],
    # 4 time stop: N bars without MFE >= x R -> close (before TP1)
    "time": [(f"ts{n}_m{m}", {E + "time_stop_bars": n, E + "time_stop_min_r": m}) for n, m in
             ((4, 0.5), (6, 0.5), (8, 0.5), (12, 0.5), (16, 0.5), (24, 0.5), (8, 0.3), (12, 0.3), (16, 0.7))]
          + [(f"maxbars{n}", {E + "max_bars_in_trade": n}) for n in (16, 32)],
    # 5 failed_breakout in transition: special management
    "fbt": [("fbt_tpr2", {FB: {"tp_remote_r": 2.0}}), ("fbt_tpr1.5", {FB: {"tp_remote_r": 1.5}}),
            ("fbt_pre_r0.5_l0", {FB: {"pre_be": "r", "pre_be_trigger": 0.5, "pre_be_lock_r": 0.0}}),
            ("fbt_pre_r0.5_l-0.3", {FB: {"pre_be": "r", "pre_be_trigger": 0.5, "pre_be_lock_r": -0.3}}),
            ("fbt_pre_px3", {FB: {"pre_be_trigger": 3.0}}),
            ("fbt_gap0.5", {FB: {"post_trail_gap": 0.5, "post_trail_gap_tp2": 0.4, "post_trail_gap_tp3": 0.3}}),
            ("fbt_tp1f70", {FB: {"tp1_frac": 0.7}}),
            ("fbt_tpr2_pre", {FB: {"tp_remote_r": 2.0, "pre_be": "r", "pre_be_trigger": 0.5, "pre_be_lock_r": 0.0}}),
            ("fbt_ts8", {FB: {"time_stop_bars": 8, "time_stop_min_r": 0.5}})],
    # entry validity / session flat (existing params, quick check)
    "misc": [("evb1", {"setups.entry_valid_bars": 1}), ("evb3", {"setups.entry_valid_bars": 3}),
             ("flat19", {"session.flat_at": "19:00"}), ("flat23", {"session.flat_at": "23:00"})],
}
cf = HERE / "combos.json"
if cf.exists():
    GROUPS.update({g: [(n, ov) for n, ov in v] for g, v in json.loads(cf.read_text(encoding="utf-8")).items()})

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
    o = m.sort_values("exit_ts"); eq = EQUITY + np.concatenate(([0.0], np.cumsum(o["pnl"].to_numpy(float))))
    peak = np.maximum.accumulate(eq); ddp = float(np.max((peak - eq) / peak) * 100)
    oi = o[(pd.to_datetime(o["entry_ts"], unit="ms", utc=True) < SPLIT).to_numpy()]
    eqi = EQUITY + np.concatenate(([0.0], np.cumsum(oi["pnl"].to_numpy(float))))
    reg = m["regime"] if "regime" in m.columns else pd.Series([""] * len(m), index=m.index)
    row = dict(name=name, all=st(m.r, m.exit_ts), IS=st(m.r[isx], m.exit_ts[isx]), OOS=st(m.r[~isx], m.exit_ts[~isx]),
               w_all=st(wr, m.exit_ts), w_IS=st(wr[isx], m.exit_ts[isx]), w_OOS=st(wr[~isx], m.exit_ts[~isx]),
               ret_pct=round((eq[-1] / EQUITY - 1) * 100, 2), dd_pct=round(ddp, 2),
               ret_IS_pct=round((eqi[-1] / EQUITY - 1) * 100, 2),
               by_setup={k: st(g.r, g.exit_ts) for k, g in m.groupby("setup")},
               by_exit={k: st(g.r, g.exit_ts) for k, g in m.groupby("exit_reason")},
               by_setup_regime={f"{a}|{b}": st(g.r, g.exit_ts) for (a, b), g in m.assign(_rg=reg).groupby(["setup", "_rg"])})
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
