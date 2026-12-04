"""High-level helpers used by the CLI tools (load data once, cache features)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from pa_engine.backtest.registry import new_run_id, period_bounds, register, run_dir, runs_on_period
from pa_engine.backtest.report import save_report
from pa_engine.backtest.runner import BacktestResult, run_backtest
from pa_engine.config import Params
from pa_engine.core.types import BarFrame
from pa_engine.data.store import load_frame, try_load_frame
from pa_engine.features.compute import Features, compute_features


@dataclass
class DataSet:
    symbol: str
    bars: BarFrame
    m1: BarFrame | None
    _features: dict[str, Features] = field(default_factory=dict)

    @classmethod
    def load(cls, symbol: str = "XAUUSD", *, use_m1: bool = True) -> "DataSet":
        bars = load_frame(symbol, "M15")
        m1 = try_load_frame(symbol, "M1") if use_m1 else None
        return cls(symbol=symbol, bars=bars, m1=m1)

    def features(self, p: Params) -> Features:
        key = json.dumps([p.features.model_dump(), p.regime.model_dump()], sort_keys=True)
        f = self._features.get(key)
        if f is None:
            f = compute_features(self.bars, p.features, p.regime)
            self._features[key] = f
        return f


def backtest(ds: DataSet, p: Params, period: str, *, save: bool = True, filters=None) -> tuple[BacktestResult, dict | None, str | None]:
    a, b = period_bounds(period)
    if filters is None:
        from pa_engine.llm.veto import build_filters

        filters = build_filters(p)
    res = run_backtest(p, ds.bars, start_ms=a, end_ms=b, m1=ds.m1, features=ds.features(p), filters=filters)
    if not save:
        return res, None, None
    run_id = new_run_id(p, period)
    summary = save_report(res, run_dir(run_id))
    summary["runs_on_this_period_before"] = runs_on_period(period)
    register(run_id, p, period, summary, llm_mode=f"context={p.llm.context},veto={p.llm.veto}")
    return res, summary, run_id
