"""Turn R-based backtest trades into account money with the live sizing rules.

Lots come from ``size_lots`` on the equity realised before each entry, so
min-lot rounding, the 2x-min-lot bump for the TP1 partial and overshoot
rejects behave as on the account. Legacy nominal-R inputs value ``partial``
lots at ``tp1_exit`` and the rest at ``runner_exit``. Placement-sized inputs
with positive ``sim_lots`` retain their actual-volume-weighted R across all
exit stages.

Leverage only sets the margin a position ties up (lots x contract x price /
leverage); with risk-based sizing it does not change the profit per trade.
A trade whose margin does not fit into the free margin is skipped.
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
    leverage: float = 100.0


def simulate_money(trades: pd.DataFrame, spec: SymbolSpec, cfg: MoneyConfig) -> pd.DataFrame:
    """One row per trade with lots, risk, margin, pnl and equity; skipped trades keep pnl 0."""
    cols = ["lots", "partial_lots", "risk_money", "risk_pct_actual", "pnl", "skipped", "equity_before", "equity_after",
            "r_money", "notional", "margin", "margin_used", "margin_level", "eff_leverage"]
    if trades.empty:
        return trades.assign(**{c: [] for c in cols})
    t = trades.sort_values(["entry_ts", "signal_id"]).reset_index(drop=True)
    mpp = spec.money_per_price_per_lot
    equity = cfg.start_equity
    open_exits: list[tuple[int, int, float, float, float]] = []  # (exit_ts, row, pnl, margin, notional)
    used = notional_open = 0.0
    out: dict[str, list] = {c: [] for c in cols if c not in ("equity_after", "r_money", "risk_pct_actual")}

    def skip(why: str) -> None:
        for c, v in (("lots", 0.0), ("partial_lots", 0.0), ("risk_money", 0.0), ("pnl", 0.0), ("skipped", why),
                     ("notional", 0.0), ("margin", 0.0), ("margin_used", round(used, 2)),
                     ("margin_level", round(equity / used * 100, 1) if used else None),
                     ("eff_leverage", round(notional_open / equity, 2) if equity > 0 else None)):
            out[c].append(v)

    for k, row in enumerate(t.itertuples(index=False)):
        while open_exits and open_exits[0][0] <= row.entry_ts:
            _, _, pnl_done, m_done, n_done = heapq.heappop(open_exits)
            equity += pnl_done
            used -= m_done
            notional_open -= n_done
        out["equity_before"].append(round(equity, 2))
        base = equity if cfg.compound else cfg.start_equity
        stop_dist = abs(float(row.entry) - float(row.init_sl))
        sim_lots = getattr(row, "sim_lots", None)
        sized_in_sim = sim_lots is not None and pd.notna(sim_lots) and float(sim_lots) > 0
        if sized_in_sim:
            # Sized at placement by the backtest (risk_basis="money"); rejects never reach here.
            sim_partial = getattr(row, "sim_partial_lots", None)
            total = float(sim_lots)
            partial = float(sim_partial) if sim_partial is not None and pd.notna(sim_partial) else 0.0
            why = None
        else:
            total, partial, why = size_lots(spec, equity=base, risk_pct=cfg.risk_pct, stop_distance=stop_dist,
                                            tp1_frac=cfg.tp1_frac, max_overshoot=cfg.max_overshoot)
        if why:
            skip(why)
            continue
        notional = total * spec.contract_size * float(row.entry)
        margin = notional / cfg.leverage if cfg.leverage > 0 else 0.0
        if equity - used < margin:
            skip(f"no_free_margin need={margin:.0f} free={equity - used:.0f}")
            continue
        if sized_in_sim:
            # Placement-sized trades carry R weighted by their actual leg volumes,
            # including TP2/TP3 legs that the two exit-price columns cannot represent.
            pnl = float(row.r) * total * stop_dist * mpp
        else:
            # Legacy R uses nominal fractions. Re-sizing can round the TP1 volume
            # or leave the whole position as a runner, so value the two real legs.
            runner_px = getattr(row, "runner_exit", None)
            runner_exit = float(runner_px) if pd.notna(runner_px) else float(row.exit_price)
            tp1_px = getattr(row, "tp1_exit", None)
            tp1_exit = float(tp1_px) if pd.notna(tp1_px) else runner_exit
            entry, side = float(row.entry), int(row.side)
            pnl = side * mpp * (partial * (tp1_exit - entry)
                                + (total - partial) * (runner_exit - entry))
        included = getattr(row, "costs_included", False)
        included = included is not None and pd.notna(included) and bool(included)
        if included:
            if not sized_in_sim:
                # Legacy price reconstruction above is gross; restore explicit
                # per-lot costs exported by the execution simulator.
                cost = getattr(row, "costs_per_lot", 0.0)
                pnl -= total * (float(cost) if cost is not None and pd.notna(cost) else 0.0)
        else:
            pnl -= total * cfg.commission_per_lot
        used += margin
        notional_open += notional
        for c, v in (("lots", total), ("partial_lots", partial), ("risk_money", round(total * stop_dist * mpp, 2)),
                     ("pnl", round(pnl, 2)), ("skipped", ""), ("notional", round(notional, 2)), ("margin", round(margin, 2)),
                     ("margin_used", round(used, 2)), ("margin_level", round(equity / used * 100, 1) if used else None),
                     ("eff_leverage", round(notional_open / equity, 2) if equity > 0 else None)):
            out[c].append(v)
        heapq.heappush(open_exits, (int(row.exit_ts), k, pnl, margin, notional))
    m = t.assign(**out)
    m["risk_pct_actual"] = np.where(m["equity_before"] > 0, m["risk_money"] / m["equity_before"] * 100, 0).round(3)
    m["r_money"] = np.where(m["risk_money"] > 0, m["pnl"] / m["risk_money"].where(m["risk_money"] > 0, 1), 0.0)
    by_exit = m.sort_values(["exit_ts", "signal_id"])
    m.loc[by_exit.index, "equity_after"] = (cfg.start_equity + by_exit["pnl"].cumsum()).round(2).to_numpy()
    return m


def max_open_risk_pct(taken: pd.DataFrame) -> float | None:
    """Largest sum of initial risk (% of equity at entry) held at the same time, stops moved to BE included."""
    if taken.empty:
        return None
    ev = sorted([(int(r.entry_ts), 1, float(r.risk_pct_actual)) for r in taken.itertuples(index=False)]
                + [(int(r.exit_ts), 0, -float(r.risk_pct_actual)) for r in taken.itertuples(index=False)])
    cur = peak = 0.0
    for _, _, d in ev:
        cur += d
        peak = max(peak, cur)
    return round(peak, 3)


def money_metrics(m: pd.DataFrame, cfg: MoneyConfig, weeks: float) -> dict:
    taken = m[m["skipped"] == ""]
    pnl = taken.sort_values("exit_ts")["pnl"].to_numpy(float)
    eq = cfg.start_equity + np.concatenate(([0.0], np.cumsum(pnl)))
    peak = np.maximum.accumulate(eq)
    dd = peak - eq
    i = int(dd.argmax()) if len(dd) else 0
    dd_pct = np.divide(dd, peak, out=np.zeros_like(dd), where=peak > 0) * 100
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    streak = best = 0
    for x in pnl:
        streak = streak + 1 if x < 0 else 0
        best = max(best, streak)
    has = len(taken) > 0
    risk_pct = taken["risk_pct_actual"].to_numpy(float) if has else np.zeros(0)
    return {
        "start_equity": round(cfg.start_equity, 2),
        "end_equity": round(float(eq[-1]), 2),
        "net_profit": round(float(pnl.sum()), 2),
        "return_pct": round(float(pnl.sum()) / cfg.start_equity * 100, 2),
        "max_dd_money": round(float(dd.max()), 2) if len(dd) else 0.0,
        "max_dd_pct": round(float(dd_pct.max()), 2) if len(dd_pct) else 0.0,
        "dd_pct_at_max_money": round(float(dd_pct[i]), 2) if len(dd_pct) else 0.0,
        "trades": int(len(taken)),
        "skipped": int((m["skipped"].astype(str) != "").sum()),
        "skipped_margin": int(m["skipped"].astype(str).str.startswith("no_free_margin").sum()),
        "win_rate": round(float((pnl > 0).mean()), 4) if len(pnl) else None,
        "avg_win": round(float(wins.mean()), 2) if len(wins) else None,
        "avg_loss": round(float(losses.mean()), 2) if len(losses) else None,
        "payoff_ratio": round(float(wins.mean() / -losses.mean()), 3) if len(wins) and len(losses) else None,
        "profit_factor": round(float(wins.sum() / -losses.sum()), 3) if len(losses) and losses.sum() < 0 else None,
        "largest_win": round(float(pnl.max()), 2) if len(pnl) else None,
        "largest_loss": round(float(pnl.min()), 2) if len(pnl) else None,
        "max_consecutive_losses": int(best),
        "avg_lots": round(float(taken["lots"].mean()), 3) if has else None,
        "avg_risk_money": round(float(taken["risk_money"].mean()), 2) if has else None,
        "avg_risk_pct": round(float(taken["risk_pct_actual"].mean()), 3) if has else None,
        "split_share": round(float((taken["partial_lots"] > 0).mean()), 3) if has else None,
        "risk_pct_p99": round(float(np.percentile(risk_pct, 99)), 3) if has else None,
        "risk_pct_max": round(float(risk_pct.max()), 3) if has else None,
        "risk_over_1_5x": int((risk_pct > 1.5 * cfg.risk_pct + 1e-9).sum()),
        "max_open_risk_pct": max_open_risk_pct(taken),
        "profit_per_week": round(float(pnl.sum()) / weeks, 2) if weeks > 0 else None,
        "leverage": cfg.leverage,
        "avg_notional": round(float(taken["notional"].mean()), 2) if has else None,
        "avg_margin": round(float(taken["margin"].mean()), 2) if has else None,
        "max_margin_used": round(float(taken["margin_used"].max()), 2) if has else None,
        "max_margin_pct": round(float((taken["margin_used"] / taken["equity_before"]).max() * 100), 2) if has else None,
        "min_margin_level": round(float(taken["margin_level"].min()), 1) if has else None,
        "avg_eff_leverage": round(float(taken["eff_leverage"].mean()), 2) if has else None,
        "max_eff_leverage": round(float(taken["eff_leverage"].max()), 2) if has else None,
    }


def monthly(m: pd.DataFrame, tz_hours: float) -> pd.DataFrame:
    taken = m[m["skipped"] == ""].copy()
    if taken.empty:
        return pd.DataFrame(columns=["month", "trades", "win_rate", "pnl", "r"])
    taken["month"] = pd.to_datetime(taken["exit_ts"] + int(tz_hours * 3_600_000), unit="ms").dt.strftime("%Y-%m")
    g = taken.groupby("month")
    return pd.DataFrame({"trades": g.size(), "win_rate": g["pnl"].apply(lambda x: (x > 0).mean()).round(3),
                         "pnl": g["pnl"].sum().round(2), "r": g["r"].sum().round(2)}).reset_index()
