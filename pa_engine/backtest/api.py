"""High-level helpers used by the CLI tools (load data once, cache features)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from pa_engine.backtest.html_report import render_backtest
from pa_engine.backtest.money import MoneyConfig, money_metrics, monthly, simulate_money
from pa_engine.backtest.registry import new_run_id, period_bounds, register, run_dir, runs_on_period
from pa_engine.backtest.report import save_report
from pa_engine.backtest.runner import BacktestResult, run_backtest
from pa_engine.config import Params
from pa_engine.core.types import BarFrame
from pa_engine.data.store import SymbolSpec, load_frame, load_spec, try_load_frame
from pa_engine.features.compute import Features, compute_features


@dataclass
class DataSet:
    symbol: str
    bars: BarFrame
    m1: BarFrame | None
    _features: dict[str, Features] = field(default_factory=dict)

    @classmethod
    def load(cls, symbol: str = "XAUUSD", *, use_m1: bool = True, timeframe: str = "M15") -> "DataSet":
        # Bars are rebuilt from dense M1 via tools/eng_rebuild_m15_from_m1.py;
        # the broker-provided higher timeframes are sparse before 2024-03.
        bars = load_frame(symbol, timeframe)
        m1 = try_load_frame(symbol, "M1") if use_m1 else None
        return cls(symbol=symbol, bars=bars, m1=m1)

    def features(self, p: Params) -> Features:
        key = json.dumps([p.features.model_dump(), p.regime.model_dump()], sort_keys=True)
        f = self._features.get(key)
        if f is None:
            f = compute_features(self.bars, p.features, p.regime)
            self._features[key] = f
        return f


def money_config(p: Params, *, equity: float = 2700.0, commission_per_lot: float = 0.0,
                 leverage: float = 100.0) -> MoneyConfig:
    return MoneyConfig(start_equity=equity, risk_pct=p.risk.risk_pct, tp1_frac=p.exits.tp1_frac,
                       max_overshoot=p.risk.max_risk_overshoot_ratio, commission_per_lot=commission_per_lot,
                       leverage=leverage)


def symbol_spec(symbol: str) -> SymbolSpec:
    try:
        return load_spec(symbol)
    except (OSError, ValueError, KeyError):
        return SymbolSpec(symbol)


def save_money_report(res: BacktestResult, summary: dict, out_dir: Path, cfg: MoneyConfig,
                      bars: BarFrame | None = None) -> dict:
    """report.html + trades_money.csv next to report.md; returns the money metrics."""
    p = res.params
    m = simulate_money(res.trades, symbol_spec(p.symbol), cfg)
    weeks = summary["period"]["weeks"]
    metrics = money_metrics(m, cfg, weeks)
    month = monthly(m, p.session.tz_offset_hours)
    out_dir.mkdir(parents=True, exist_ok=True)
    m.drop(columns=[c for c in m.columns if c.startswith("f_")]).to_csv(out_dir / "trades_money.csv", index=False, encoding="utf-8-sig")
    price_ms = price_close = None
    if bars is not None and len(bars.ts):
        mask = (bars.ts >= res.start_ms) & (bars.ts < res.end_ms)
        if mask.any():
            price_ms, price_close = bars.ts[mask], bars.close[mask]
    (out_dir / "report.html").write_text(
        render_backtest(summary, m, metrics, month, cfg=cfg, tz_hours=p.session.tz_offset_hours, params_note=p.note,
                        price_ms=price_ms, price_close=price_close, price_symbol=p.symbol, bars=bars),
        encoding="utf-8")
    (out_dir / "money.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    return metrics


def backtest(ds: DataSet, p: Params, period: str, *, save: bool = True, filters=None,
             money: MoneyConfig | None = None) -> tuple[BacktestResult, dict | None, str | None]:
    a, b = period_bounds(period)
    tp1_hook = None
    if filters is None:
        from pa_engine.llm.bundle import build_llm

        bundle = build_llm(p)
        filters, tp1_hook = bundle.filters, bundle.tp1_hook
    money = money or money_config(p)
    sizing = {}
    if p.risk.risk_basis == "money":
        sizing = {"spec": symbol_spec(p.symbol), "equity": money.start_equity, "compound": money.compound}
    res = run_backtest(p, ds.bars, start_ms=a, end_ms=b, m1=ds.m1, features=ds.features(p),
                       filters=filters, tp1_hook=tp1_hook, **sizing)
    if not save:
        return res, None, None
    run_id = new_run_id(p, period)
    summary = save_report(res, run_dir(run_id))
    summary["money"] = save_money_report(res, summary, run_dir(run_id), money, bars=ds.bars)
    summary["runs_on_this_period_before"] = runs_on_period(period)
    register(run_id, p, period, summary,
             llm_mode=f"context={p.llm.context},veto={p.llm.veto},tp1={p.llm.tp1}")
    return res, summary, run_id
