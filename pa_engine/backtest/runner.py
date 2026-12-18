"""Event-driven backtest: the same Engine as live, with SimBroker."""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field

import pandas as pd

from pa_engine.config import Params
from pa_engine.core.types import BarFrame
from pa_engine.data.store import SymbolSpec
from pa_engine.engine.core import Engine, EventLog, SignalFilter
from pa_engine.exec.sim_broker import SimBroker
from pa_engine.features.compute import REGIMES, Features, compute_features

WARMUP_BARS = 300


@dataclass
class BacktestResult:
    params: Params
    trades: pd.DataFrame
    start_ms: int
    end_ms: int
    bars: int
    placed: int
    cancelled: Counter
    blocked: Counter
    vetoed: Counter
    m1_coverage: float
    seconds: float
    regime_share: dict = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)


def trades_frame(trades) -> pd.DataFrame:
    rows = []
    for t in trades:
        meta = t.meta if isinstance(t.meta, dict) else {}
        feats = meta.get("features", {})
        legs = meta.get("legs") or []
        split = len(legs) == 2
        rows.append(
            {
                "trade_id": t.trade_id,
                "signal_id": t.signal_id,
                "setup": t.setup,
                "side": t.side,
                "signal_ts": t.signal_ts,
                "entry_ts": t.entry_ts,
                "exit_ts": t.exit_ts,
                "entry": t.entry,
                "init_sl": t.init_sl,
                "exit_price": t.exit_price,
                "r": t.r,
                "mae_r": t.mae_r,
                "mfe_r": t.mfe_r,
                "bars_held": t.bars_held,
                "exit_reason": t.exit_reason,
                "regime": t.regime,
                "zone_id": t.zone_id,
                "reentry_n": int(meta.get("reentry_n", 0)),
                "tp1": meta.get("tp1"),
                "tp_remote": meta.get("tp_remote"),
                "tp1_frac": legs[0]["frac"] if split else 0.0,
                "tp1_exit": legs[0]["exit"] if split else None,
                "runner_exit": legs[-1]["exit"] if legs else t.exit_price,
                "sim_lots": meta.get("lots"),
                "sim_partial_lots": meta.get("partial_lots"),
                **{k: meta.get(k) for k in ("gross_r", "cost_r", "commission_per_lot",
                    "overnight_per_lot", "overnight_days", "costs_per_lot", "costs_included")},
                **{f"f_{k}": v for k, v in feats.items() if k != "regime"},
            }
        )
    cols = ["trade_id", "signal_id", "setup", "side", "signal_ts", "entry_ts", "exit_ts", "entry", "init_sl",
            "exit_price", "r", "mae_r", "mfe_r", "bars_held", "exit_reason", "regime", "zone_id",
            "tp1", "tp_remote", "tp1_frac", "tp1_exit", "runner_exit", "sim_lots", "sim_partial_lots",
            "gross_r", "cost_r", "commission_per_lot", "overnight_per_lot", "overnight_days",
            "costs_per_lot", "costs_included"]
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=cols)


def run_backtest(
    params: Params,
    bars: BarFrame,
    *,
    start_ms: int,
    end_ms: int,
    m1: BarFrame | None = None,
    features: Features | None = None,
    filters: list[SignalFilter] | None = None,
    tp1_hook=None,
    keep_events: bool = False,
    spec: SymbolSpec | None = None,
    equity: float | None = None,
    compound: bool = True,
) -> BacktestResult:
    """``bars`` should include history before ``start_ms`` for indicator warm-up.

    ``spec`` + ``equity`` size every order at placement (needed for risk_basis="money").
    """
    t0 = time.perf_counter()
    f = features or compute_features(bars, params.features, params.regime)
    broker = SimBroker(params, bars, f, m1, spec=spec, equity=equity, compound=compound)
    kinds = Counter()
    blocked, vetoed = Counter(), Counter()

    def count_event(event: dict) -> None:
        kinds[event["kind"]] += 1
        if event["kind"] == "blocked":
            blocked[event["reason"]] += 1
        elif event["kind"] == "veto":
            vetoed[event["reason"]] += 1

    log = EventLog(keep=keep_events, sink=count_event)
    engine = Engine(params, broker, filters=filters, tp1_hook=tp1_hook, log=log)
    broker.engine = engine
    i0 = max(WARMUP_BARS, bars.index_at_or_after(start_ms))
    i1 = bars.index_at_or_after(end_ms)
    for i in range(i0, i1):
        broker.process_bar(i)
        engine.on_bar_close(bars, f, i)
    if i1 > i0:
        broker._i = i1 - 1
        for pos in list(broker.positions()):
            broker.close_position(pos.id, "end_of_data")
    return BacktestResult(
        params=params,
        trades=trades_frame(broker.trades),
        start_ms=int(bars.ts[i0]) if i1 > i0 else start_ms,
        end_ms=int(bars.ts[i1 - 1]) + bars.tf_ms if i1 > i0 else end_ms,
        bars=max(0, i1 - i0),
        placed=kinds["placed"],
        cancelled=Counter(reason for _, reason in broker.cancelled),
        blocked=blocked,
        vetoed=vetoed,
        m1_coverage=broker.m1_bars_used / max(1, broker.exec_bars_seen),
        seconds=time.perf_counter() - t0,
        regime_share={REGIMES[k]: round(v / max(1, i1 - i0), 4) for k, v in sorted(Counter(f.regime[i0:i1].tolist()).items())},
        events=log.events if keep_events else [],
    )
