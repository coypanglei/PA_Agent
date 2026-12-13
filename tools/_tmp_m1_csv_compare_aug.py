"""Four-way M15/M1 money summary on Aug26→CSV-end (screenshot-comparable window)."""
from __future__ import annotations

import json
import os

import pandas as pd

from pa_engine.backtest.api import DataSet, money_config, symbol_spec
from pa_engine.backtest.money import money_metrics, simulate_money
from pa_engine.backtest.runner import run_backtest
from pa_engine.config import ROOT, load_params, with_overrides
from pa_engine.llm.bundle import build_llm

LLM_MODEL = "buddy/deepseek-v4.1-flash"


def run_one(ds, label, overrides, start_ms, end_ms, use_m1):
    base = load_params("v004")
    p = with_overrides(base, overrides).model_copy(update={"version": label})
    money = money_config(p, equity=2700.0, leverage=100.0)
    bundle = build_llm(p, model=LLM_MODEL)
    res = run_backtest(
        p,
        ds.bars,
        start_ms=start_ms,
        end_ms=end_ms,
        m1=ds.m1 if use_m1 else None,
        features=ds.features(p),
        filters=bundle.filters,
        tp1_hook=bundle.tp1_hook,
    )
    weeks = max((end_ms - start_ms) / (7 * 24 * 3600 * 1000), 1e-9)
    mm = money_metrics(simulate_money(res.trades, symbol_spec(p.symbol), money), money, weeks)
    return {
        "n": int(len(res.trades)),
        "r_total": round(float(res.trades["r"].sum()), 3) if len(res.trades) else 0.0,
        "r_per_week": round(float(res.trades["r"].sum()) / weeks, 4) if len(res.trades) else 0.0,
        "m1_coverage": round(res.m1_coverage, 3),
        "return_pct": mm["return_pct"],
        "max_dd_pct": mm["max_dd_pct"],
        "llm_stats": bundle.stats,
    }


def main():
    ds = DataSet.load("XAUUSD", use_m1=True)
    start_ms = int(pd.Timestamp("2026-08-26", tz="UTC").timestamp() * 1000)
    end_ms = int(ds.m1.ts[-1]) + 60_000
    configs = [
        ("v004", {}),
        ("+tp1", {"llm.tp1": "cached", "llm.prompt_version": "v2"}),
        ("+context", {"llm.context": "cached", "llm.prompt_version": "v2", "llm.use": ["day_type"]}),
        (
            "+tp1+context",
            {
                "llm.tp1": "cached",
                "llm.context": "cached",
                "llm.prompt_version": "v2",
                "llm.use": ["day_type"],
            },
        ),
    ]
    rows = []
    for label, ov in configs:
        a = run_one(ds, label, ov, start_ms, end_ms, False)
        b = run_one(ds, label, ov, start_ms, end_ms, True)
        print(label, "M15", a["return_pct"], a["max_dd_pct"], a["n"], a["llm_stats"])
        print(label, "M1 ", b["return_pct"], b["max_dd_pct"], b["n"], b["m1_coverage"], b["llm_stats"])
        rows.append({"label": label, "m15": a, "m1": b})
    out = {
        "window": {
            "start": str(pd.to_datetime(start_ms, unit="ms", utc=True)),
            "end": str(pd.to_datetime(end_ms, unit="ms", utc=True)),
        },
        "rows": rows,
    }
    path = ROOT / "reports" / "backtest" / "_m1_csv_fourway_aug26_summary.json"
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print("wrote", path)
    print(f"\n窗口 {out['window']['start']} → {out['window']['end']}")
    print(f"{'配置':<16} {'M15-only':>12} {'M1回放':>12} 差异")
    for r in rows:
        m15, m1 = r["m15"], r["m1"]
        diff = f"金额 {m1['return_pct']-m15['return_pct']:+.1f}pp；回撤 {m15['max_dd_pct']:.1f}%→{m1['max_dd_pct']:.1f}%"
        print(f"{r['label']:<16} {m15['return_pct']:>+11.1f}% {m1['return_pct']:>+11.1f}% {diff}")


if __name__ == "__main__":
    main()
