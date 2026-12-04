"""Turn R-based backtest trades into account money with the live sizing rules.

Lots come from ``size_lots`` on the equity realised before each entry, so
min-lot rounding, the 2x-min-lot bump for the TP1 partial and overshoot
rejects behave as on the account. Each part is valued at its own exit:
``partial`` lots at ``tp1_exit`` and the rest at ``runner_exit``.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass

import numpy as np
import pandas as pd

from pa_engine.data.store import SymbolSpec
from pa_engine.risk.sizing import size_lots


@dataclass
class MoneyConfig:
    start_equity: float = 2700.0
    risk_pct: float = 1.0
    tp1_frac: float = 0.5
    max_overshoot: float = 1.5
    commission_per_lot: float = 0.0  # round turn, account currency
    compound: bool = True


def simulate_money(trades: pd.DataFrame, spec: SymbolSpec, cfg: MoneyConfig) -> pd.DataFrame:
    """One row per trade with lots, risk money, pnl and equity after exit; skipped trades keep pnl 0."""
    if trades.empty:
        return trades.assign(lots=[], partial_lots=[], risk_money=[], risk_pct_actual=[], pnl=[], skipped=[],
                             equity_before=[], equity_after=[])
    t = trades.sort_values(["entry_ts", "signal_id"]).reset_index(drop=True)
    mpp = spec.money_per_price_per_lot
    equity = cfg.start_equity
    open_exits: list[tuple[int, int, float]] = []  # (exit_ts, row, pnl)
    lots, partials, risks, pnls, skipped, eq_before = [], [], [], [], [], []
    for k, row in enumerate(t.itertuples(index=False)):
        while open_exits and open_exits[0][0] <= row.entry_ts:
            equity += heapq.heappop(open_exits)[2]
        base = equity if cfg.compound else cfg.start_equity
        stop_dist = abs(float(row.entry) - float(row.init_sl))
        total, partial, why = size_lots(spec, equity=base, risk_pct=cfg.risk_pct, stop_distance=stop_dist,
                                        tp1_frac=cfg.tp1_frac, max_overshoot=cfg.max_overshoot)
        eq_before.append(round(equity, 2))
        if why:
            lots.append(0.0); partials.append(0.0); risks.append(0.0); pnls.append(0.0); skipped.append(why)
            continue
        side = int(row.side)
        runner_exit = float(row.runner_exit) if pd.notna(row.runner_exit) else float(row.exit_price)
        tp1_exit = float(row.tp1_exit) if pd.notna(row.tp1_exit) else runner_exit
        if partial > 0:
            pnl = (partial * (tp1_exit - row.entry) + (total - partial) * (runner_exit - row.entry)) * side * mpp
        else:
            pnl = total * (float(row.exit_price) - row.entry) * side * mpp
        pnl -= total * cfg.commission_per_lot
        lots.append(total); partials.append(partial); risks.append(round(total * stop_dist * mpp, 2))
        pnls.append(round(pnl, 2)); skipped.append("")
        heapq.heappush(open_exits, (int(row.exit_ts), k, pnl))
    out = t.assign(lots=lots, partial_lots=partials, risk_money=risks, pnl=pnls, skipped=skipped, equity_before=eq_before)
    out["risk_pct_actual"] = np.where(out["equity_before"] > 0, out["risk_money"] / out["equity_before"] * 100, 0).round(3)
    out["r_money"] = np.where(out["risk_money"] > 0, out["pnl"] / out["risk_money"].where(out["risk_money"] > 0, 1), 0.0)
    by_exit = out.sort_values(["exit_ts", "signal_id"])
    out.loc[by_exit.index, "equity_after"] = (cfg.start_equity + by_exit["pnl"].cumsum()).round(2).to_numpy()
    return out


def money_metrics(m: pd.DataFrame, cfg: MoneyConfig, weeks: float) -> dict:
    taken = m[m["skipped"] == ""]
    pnl = taken.sort_values("exit_ts")["pnl"].to_numpy(float)
    eq = cfg.start_equity + np.concatenate(([0.0], np.cumsum(pnl)))
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    i = int(dd.argmax()) if len(dd) else 0
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    streak = best = 0
    for x in pnl:
        streak = streak + 1 if x < 0 else 0
        best = max(best, streak)
    return {
        "start_equity": round(cfg.start_equity, 2),
        "end_equity": round(float(eq[-1]), 2),
        "net_profit": round(float(pnl.sum()), 2),
        "return_pct": round(float(pnl.sum()) / cfg.start_equity * 100, 2),
        "max_dd_money": round(float(dd.max()), 2) if len(dd) else 0.0,
        "max_dd_pct": round(float(dd[i] / peak[i] * 100), 2) if len(dd) and peak[i] > 0 else 0.0,
        "trades": int(len(taken)),
        "skipped": int((m["skipped"] != "").sum()),
        "win_rate": round(float((pnl > 0).mean()), 4) if len(pnl) else None,
        "avg_win": round(float(wins.mean()), 2) if len(wins) else None,
        "avg_loss": round(float(losses.mean()), 2) if len(losses) else None,
        "payoff_ratio": round(float(wins.mean() / -losses.mean()), 3) if len(wins) and len(losses) else None,
        "profit_factor": round(float(wins.sum() / -losses.sum()), 3) if len(losses) and losses.sum() < 0 else None,
        "largest_win": round(float(pnl.max()), 2) if len(pnl) else None,
        "largest_loss": round(float(pnl.min()), 2) if len(pnl) else None,
        "max_consecutive_losses": int(best),
        "avg_lots": round(float(taken["lots"].mean()), 3) if len(taken) else None,
        "avg_risk_money": round(float(taken["risk_money"].mean()), 2) if len(taken) else None,
        "avg_risk_pct": round(float(taken["risk_pct_actual"].mean()), 3) if len(taken) else None,
        "split_share": round(float((taken["partial_lots"] > 0).mean()), 3) if len(taken) else None,
        "profit_per_week": round(float(pnl.sum()) / weeks, 2) if weeks > 0 else None,
    }


def monthly(m: pd.DataFrame, tz_hours: float) -> pd.DataFrame:
    taken = m[m["skipped"] == ""].copy()
    if taken.empty:
        return pd.DataFrame(columns=["month", "trades", "win_rate", "pnl", "r"])
    taken["month"] = pd.to_datetime(taken["exit_ts"] + int(tz_hours * 3_600_000), unit="ms").dt.strftime("%Y-%m")
    g = taken.groupby("month")
    return pd.DataFrame({"trades": g.size(), "win_rate": g["pnl"].apply(lambda x: (x > 0).mean()).round(3),
                         "pnl": g["pnl"].sum().round(2), "r": g["r"].sum().round(2)}).reset_index()
