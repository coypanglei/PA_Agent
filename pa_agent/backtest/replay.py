"""One-position replay: collapse repeated plans, then fill on later bars.

A live session rewrites the same limit every few minutes. Those rows are one
idea, not many trades. While a position is open, later plans are ignored.
An unfilled plan is replaced when the next distinct plan appears.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from pa_agent.backtest.history import decision_ms_local, forward_bars_after_ms, forward_closed_bars, scale_fill_bars
from pa_agent.backtest.simulator import TradeOutcome, simulate_trade_on_bars
from pa_agent.config.paths import SETTINGS_JSON_PATH
from pa_agent.config.settings import load_settings
from pa_agent.util.trade_metrics import atr14_at_index, min_stop_risk_required
from pa_agent.backtest.trade_records import TradeSignal
from pa_agent.data.base import KlineBar
from pa_agent.data.bar_close_wait import timeframe_to_seconds

_FILLED = {TradeOutcome.STOP, TradeOutcome.TARGET, TradeOutcome.OPEN}


@dataclass(frozen=True)
class CollapsedPlan:
    signal: TradeSignal
    repeats: int
    last_time: datetime


def _prices_close(a: TradeSignal, b: TradeSignal) -> bool:
    risk = abs(float(a.entry_price or 0) - float(a.stop_loss_price or 0)) or 1.0
    tol = max(1.0, 0.25 * risk)
    return (
        abs(float(a.entry_price or 0) - float(b.entry_price or 0)) <= tol
        and abs(float(a.stop_loss_price or 0) - float(b.stop_loss_price or 0)) <= tol
        and abs(float(a.take_profit_price or 0) - float(b.take_profit_price or 0)) <= tol
    )


def collapse_plans(
    signals: list[TradeSignal],
    *,
    max_gap: timedelta = timedelta(hours=6),
) -> list[CollapsedPlan]:
    """Merge consecutive rows that repeat the same order."""
    ordered = sorted(signals, key=lambda s: s.record_time)
    plans: list[CollapsedPlan] = []
    for sig in ordered:
        if (
            plans
            and sig.order_direction == plans[-1].signal.order_direction
            and sig.order_type == plans[-1].signal.order_type
            and sig.record_time - plans[-1].last_time <= max_gap
            and _prices_close(plans[-1].signal, sig)
        ):
            prev = plans[-1]
            plans[-1] = CollapsedPlan(prev.signal, prev.repeats + 1, sig.record_time)
            continue
        plans.append(CollapsedPlan(sig, 1, sig.record_time))
    return plans


def _tf_ms(timeframe: str) -> int:
    seconds = timeframe_to_seconds(timeframe)
    if not seconds:
        raise ValueError(f"unsupported timeframe {timeframe}")
    return int(seconds * 1000)


def last_closed_index(bars_asc: list[KlineBar], decision_ms: int, tf_ms: int) -> int | None:
    """Last bar whose period had ended at decision_ms."""
    idx: int | None = None
    for i, bar in enumerate(bars_asc):
        if int(bar.ts_open) + tf_ms <= decision_ms:
            idx = i
        else:
            break
    return idx


def _median_range(bars_asc: list[KlineBar], idx: int) -> float:
    start = max(0, idx - 13)
    ranges = [float(b.high) - float(b.low) for b in bars_asc[start : idx + 1]]
    ranges = [r for r in ranges if r > 0]
    if not ranges:
        return 0.0
    ranges.sort()
    return ranges[len(ranges) // 2]


def _iso(ms: int | None) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M")


def _trade_row(
    *,
    plan: CollapsedPlan,
    outcome: str,
    pnl_r: float | None,
    fill_t: int | None,
    exit_t: int | None,
    tight: bool,
    note: str,
) -> dict:
    sig = plan.signal
    return {
        "decision": sig.record_time.strftime("%Y-%m-%d %H:%M"),
        "direction": sig.order_direction,
        "order_type": sig.order_type,
        "entry": sig.entry_price,
        "stop": sig.stop_loss_price,
        "tp": sig.take_profit_price,
        "outcome": outcome,
        "pnl_r": None if pnl_r is None else round(float(pnl_r), 3),
        "fill_t": _iso(fill_t),
        "exit_t": _iso(exit_t),
        "repeats": plan.repeats,
        "tight": tight,
        "note": note,
    }


def replay_plans(
    plans: list[CollapsedPlan],
    bars_asc: list[KlineBar],
    timeframe: str,
    *,
    max_fill_bars: int = 40,
    exec_bars_asc: list[KlineBar] | None = None,
    exec_timeframe: str = "5m",
) -> list[dict]:
    """Simulate plans in order. One position. Unfilled plans yield to the next one."""
    tf_ms = _tf_ms(timeframe)
    use_exec = bool(exec_bars_asc)
    exec_tf_ms = _tf_ms(exec_timeframe) if use_exec else tf_ms
    fill_cap = scale_fill_bars(tf_ms, exec_tf_ms, max_fill_bars) if use_exec else max_fill_bars
    rows: list[dict] = []
    busy_until = 0
    try:
        risk_settings = load_settings(SETTINGS_JSON_PATH).risk
    except (OSError, ValueError):
        risk_settings = None
    for i, plan in enumerate(plans):
        decision_ms = decision_ms_local(plan.signal.record_time)
        if decision_ms < busy_until:
            rows.append(
                _trade_row(
                    plan=plan,
                    outcome="skipped",
                    pnl_r=None,
                    fill_t=None,
                    exit_t=None,
                    tight=False,
                    note="持仓未结束，忽略",
                )
            )
            continue

        idx = last_closed_index(bars_asc, decision_ms, tf_ms)
        if idx is None:
            rows.append(
                _trade_row(
                    plan=plan,
                    outcome="expired",
                    pnl_r=0.0,
                    fill_t=None,
                    exit_t=None,
                    tight=False,
                    note="决策时刻之前没有已收盘 K 线",
                )
            )
            continue

        next_ms = None
        if i + 1 < len(plans):
            next_ms = decision_ms_local(plans[i + 1].signal.record_time)
        after_ms = int(bars_asc[idx].ts_open) + tf_ms
        if use_exec:
            forward = forward_bars_after_ms(exec_bars_asc, after_ms)
        else:
            forward = forward_closed_bars(bars_asc, after_index=idx)
        fill_limit = fill_cap
        if next_ms is not None:
            before_next = sum(1 for b in forward if int(b.ts_open) < next_ms)
            fill_limit = max(1, min(fill_cap, before_next))

        sig = plan.signal
        entry = float(sig.entry_price or 0)
        stop = float(sig.stop_loss_price or 0)
        risk_dist = abs(entry - stop)
        min_req = min_stop_risk_required(
            risk_settings=risk_settings,
            bars_asc=bars_asc,
            bar_index=idx,
            atr=atr14_at_index(bars_asc, idx),
        )
        if min_req > 0 and risk_dist < min_req:
            rows.append(
                _trade_row(
                    plan=plan,
                    outcome="cancelled",
                    pnl_r=0.0,
                    fill_t=None,
                    exit_t=None,
                    tight=True,
                    note=f"止损过窄已拒（需≥{min_req:.2f}，实际 {risk_dist:.2f}）",
                )
            )
            continue

        sim = simulate_trade_on_bars(
            order_type=sig.order_type,
            direction=sig.order_direction,
            entry=float(sig.entry_price or 0),
            stop=float(sig.stop_loss_price or 0),
            take_profit=float(sig.take_profit_price or 0),
            forward_bars=forward,
            max_bars_to_fill=fill_limit,
        )
        outcome = sim.outcome.value
        note = sim.note or ""
        if sim.outcome == TradeOutcome.EXPIRED and next_ms is not None and fill_limit < max_fill_bars:
            outcome = "replaced"
            note = "未成交，被下一笔计划替换"
        elif sim.outcome == TradeOutcome.CANCELLED:
            note = note or "触发前止损被碰到，计划作废"

        risk = abs(float(sig.entry_price or 0) - float(sig.stop_loss_price or 0))
        med = _median_range(bars_asc, idx)
        tight = bool(med > 0 and risk < 0.6 * med)
        if tight and outcome in ("stop", "target", "open"):
            note = (note + "；" if note else "") + "止损窄于近期振幅，结果偏乐观"

        if sim.outcome in _FILLED and sim.exit_bar_ts:
            busy_until = int(sim.exit_bar_ts) + (exec_tf_ms if use_exec else tf_ms)
        rows.append(
            _trade_row(
                plan=plan,
                outcome=outcome,
                pnl_r=sim.pnl_r,
                fill_t=sim.fill_bar_ts,
                exit_t=sim.exit_bar_ts,
                tight=tight,
                note=note,
            )
        )
    return rows


def summarize(raw_count: int, rows: list[dict]) -> dict:
    closed = [r for r in rows if r["outcome"] in ("stop", "target") and r["pnl_r"] is not None]
    floating = [r for r in rows if r["outcome"] == "open" and r["pnl_r"] is not None]
    filled = [r for r in rows if r["outcome"] in ("stop", "target", "open")]
    attempts = [r for r in rows if r["outcome"] != "skipped"]
    wins = sum(1 for r in closed if float(r["pnl_r"]) > 0)
    losses = sum(1 for r in closed if float(r["pnl_r"]) < 0)
    streak = 0
    worst = 0
    for r in closed:
        if float(r["pnl_r"]) < 0:
            streak += 1
            worst = max(worst, streak)
        else:
            streak = 0
    tight = [r for r in closed if r["tight"]]
    equity: list[dict] = []
    total = 0.0
    for r in closed:
        total += float(r["pnl_r"])
        equity.append({"t": r["exit_t"] or r["decision"], "r": round(total, 3)})
    return {
        "raw_signals": raw_count,
        "plans": len(rows),
        "attempts": len(attempts),
        "filled": len(filled),
        "wins": wins,
        "losses": losses,
        "sum_r": round(sum(float(r["pnl_r"]) for r in closed), 3),
        "floating_r": round(sum(float(r["pnl_r"]) for r in floating), 3),
        "replaced": sum(1 for r in rows if r["outcome"] == "replaced"),
        "expired": sum(1 for r in rows if r["outcome"] == "expired"),
        "cancelled": sum(1 for r in rows if r["outcome"] == "cancelled"),
        "skipped_open": sum(1 for r in rows if r["outcome"] == "skipped"),
        "tight_stops": len(tight),
        "tight_sum_r": round(sum(float(r["pnl_r"]) for r in tight), 3),
        "max_loss_streak": worst,
        "fill_rate": round(len(filled) / len(attempts), 3) if attempts else 0.0,
        "equity": equity,
    }


def window_bars(
    bars_asc: list[KlineBar],
    rows: list[dict],
    timeframe: str,
    *,
    pad: int = 30,
) -> list[dict]:
    """Candles covering the decisions, with a few bars of context."""
    if not bars_asc:
        return []
    tf_ms = _tf_ms(timeframe)
    times = [decision_ms_local(datetime.strptime(r["decision"], "%Y-%m-%d %H:%M")) for r in rows if r.get("decision")]
    if not times:
        chosen = bars_asc[-min(len(bars_asc), 200) :]
    else:
        start_ms = min(times) - pad * tf_ms
        end_ms = max(times) + pad * tf_ms
        for r in rows:
            for key in ("fill_t", "exit_t"):
                text = r.get(key) or ""
                if not text:
                    continue
                end_ms = max(end_ms, decision_ms_local(datetime.strptime(text, "%Y-%m-%d %H:%M")) + pad * tf_ms)
        chosen = [b for b in bars_asc if start_ms <= int(b.ts_open) <= end_ms]
        if len(chosen) > 1200:
            chosen = chosen[-1200:]
    return [
        {
            "t": int(b.ts_open),
            "o": float(b.open),
            "h": float(b.high),
            "l": float(b.low),
            "c": float(b.close),
        }
        for b in chosen
    ]


def window_exec_bars(
    exec_bars_asc: list[KlineBar],
    rows: list[dict],
    *,
    exec_tf_ms: int = 300_000,
    pad_bars: int = 36,
) -> list[dict]:
    """5m (or other exec tf) candles covering fills and exits for the desk detail modal."""
    if not exec_bars_asc:
        return []
    start_ms: int | None = None
    end_ms: int | None = None
    for r in rows:
        for key in ("fill_t", "exit_t", "decision"):
            text = r.get(key) or ""
            if not text:
                continue
            ms = decision_ms_local(datetime.strptime(text, "%Y-%m-%d %H:%M"))
            if start_ms is None or ms < start_ms:
                start_ms = ms
            if end_ms is None or ms > end_ms:
                end_ms = ms
    if start_ms is None or end_ms is None:
        chosen = exec_bars_asc[-min(len(exec_bars_asc), 400) :]
    else:
        pad_ms = pad_bars * exec_tf_ms
        start_ms -= pad_ms
        end_ms += pad_ms
        chosen = [b for b in exec_bars_asc if start_ms <= int(b.ts_open) <= end_ms]
        if len(chosen) > 2000:
            chosen = chosen[-2000:]
    return [
        {
            "t": int(b.ts_open),
            "o": float(b.open),
            "h": float(b.high),
            "l": float(b.low),
            "c": float(b.close),
        }
        for b in chosen
    ]
