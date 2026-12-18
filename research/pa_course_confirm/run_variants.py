"""离线完整回测若干参数，输出样本内/外与资金口径统计。不连 MT5（只读本地 bars）。
用法: python research/pa_course_confirm/run_variants.py v038 v038_tp1_2r ..."""
import json, sys, pathlib
import numpy as np, pandas as pd
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from pa_engine.backtest.api import DataSet, backtest, money_config
from pa_engine.backtest.registry import run_dir
from pa_engine.config import load_params

PERIOD, EQUITY, SPLIT = "2021-01-01..2026-12-10", 3975.0, pd.Timestamp("2025-07-01", tz="UTC")
OUT = pathlib.Path(__file__).resolve().parent / "results.jsonl"

def st(r, ex):
    r = np.asarray(r, float)[np.argsort(np.asarray(ex), kind="stable")]
    if len(r) == 0: return dict(n=0)
    eq = np.cumsum(r); dd = float(np.max(np.maximum.accumulate(np.concatenate(([0], eq)))[1:] - eq))
    return dict(n=len(r), win=round(float((r > 0).mean()), 4), tot=round(float(r.sum()), 3), exp=round(float(r.mean()), 4), dd=round(max(dd, 0), 3))

ds = DataSet.load("XAUUSD", use_m1=True, timeframe="M15")
for name in sys.argv[1:]:
    p = load_params(name)
    assert p.llm.context == "off" and p.llm.veto == "off" and p.llm.tp1 == "off", "LLM must be off"
    _, s, run_id = backtest(ds, p, PERIOD, money=money_config(p, equity=EQUITY))
    m = pd.read_csv(run_dir(run_id) / "trades_money.csv")
    m = m[m["skipped"].fillna("") == ""] if "skipped" in m else m
    ets = pd.to_datetime(m["entry_ts"], unit="ms", utc=True)
    isx = (ets < SPLIT).to_numpy()
    # 资金口径 R：每笔盈亏 / (入场前权益 x risk_pct)，加仓的单会按实际倍数计
    wr = (m["pnl"] / (m["equity_before"] * p.risk.risk_pct / 100.0)).to_numpy()
    rm = (m["risk_pct_actual"] / p.risk.risk_pct).to_numpy()
    row = dict(name=name, run_id=run_id, all=st(m.r, m.exit_ts), IS=st(m.r[isx], m.exit_ts[isx]), OOS=st(m.r[~isx], m.exit_ts[~isx]),
               w_all=st(wr, m.exit_ts), w_IS=st(wr[isx], m.exit_ts[isx]), w_OOS=st(wr[~isx], m.exit_ts[~isx]),
               boosted=int((rm >= 1.3).sum()), money={k: s["money"][k] for k in ("end_equity", "return_pct", "max_dd_pct", "max_open_risk_pct", "risk_pct_max")},
               overall={k: s["overall"][k] for k in ("n", "win_rate", "total_r", "expectancy_r", "max_dd_r", "pf")},
               blocked=s["funnel"]["blocked"])
    # 与近似评估同口径的 $50 标记（信号K=signal_ts 前一根；极值=信号K及前2根的低/高）
    b = ds.bars; atr = ds.features(p).atr
    si = np.searchsorted(b.ts, m["signal_ts"].to_numpy(np.int64)) - 1
    side = m["side"].to_numpy()
    ext = np.array([b.low[max(0, k - 2):k + 1].min() if sd == 1 else b.high[max(0, k - 2):k + 1].max() for k, sd in zip(si, side)])
    dist = np.abs(ext - np.round(ext / 50) * 50)
    for lab, fl in (("near50_0.2atr", dist <= 0.2 * atr[si]), ("near50_2usd", dist <= 2.0)):
        row[lab] = dict(st(m.r[fl], m.exit_ts[fl]), IS=st(m.r[fl & isx], m.exit_ts[fl & isx]), OOS=st(m.r[fl & ~isx], m.exit_ts[fl & ~isx]),
                        risk_x_mean=round(float(rm[fl].mean()), 3) if fl.any() else None)
    print(json.dumps(row, ensure_ascii=False))
    with OUT.open("a", encoding="utf-8") as fh: fh.write(json.dumps(row, ensure_ascii=False) + "\n")

