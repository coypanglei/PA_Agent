"""Refresh forward-bar simulation for shadow / production decisions on pending JSON."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from pa_agent.backtest.simulator import SimulatedTrade, TradeOutcome, simulate_trade_on_bars
from pa_agent.data.base import KlineBar
from pa_agent.data.bar_close_wait import timeframe_to_seconds

logger = logging.getLogger(__name__)


def _sim_to_dict(sim: SimulatedTrade) -> dict[str, Any]:
    return {
        "outcome": sim.outcome.value if isinstance(sim.outcome, TradeOutcome) else str(sim.outcome),
        "pnl_r": sim.pnl_r,
        "fill_bar_ts": sim.fill_bar_ts,
        "exit_bar_ts": sim.exit_bar_ts,
        "exit_price": sim.exit_price,
        "bars_waited_entry": sim.bars_waited_entry,
        "bars_in_trade": sim.bars_in_trade,
        "note": sim.note,
    }


def _bars_from_kline_dicts(rows: list[dict]) -> list[KlineBar]:
    """Record kline_data is newest-first (K1=index 0)."""
    out: list[KlineBar] = []
    for pos, row in enumerate(reversed(rows)):
        try:
            out.append(
                KlineBar(
                    seq=int(row.get("seq") or (len(rows) - pos)),
                    ts_open=float(row["ts_open"]),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row.get("volume") or 0),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _forward_after_ms(
    bars_asc: list[KlineBar],
    after_ms: int,
    timeframe: str,
) -> list[KlineBar]:
    tf_s = timeframe_to_seconds(timeframe)
    if not tf_s:
        return []
    tf_ms = int(tf_s * 1000)
    fwd: list[KlineBar] = []
    for bar in bars_asc:
        if int(bar.ts_open) + tf_ms > after_ms:
            fwd.append(bar)
    return fwd


def sim_decision_dict(
    decision: dict[str, Any],
    forward_bars: list[KlineBar],
    *,
    max_bars_to_fill: int = 40,
) -> dict[str, Any]:
    inner = decision.get("decision") if isinstance(decision.get("decision"), dict) else decision
    if not isinstance(inner, dict):
        inner = {}
    sim = simulate_trade_on_bars(
        order_type=str(inner.get("order_type") or ""),
        direction=inner.get("order_direction"),
        entry=inner.get("entry_price") or 0,
        stop=inner.get("stop_loss_price") or 0,
        take_profit=inner.get("take_profit_price") or 0,
        forward_bars=forward_bars,
        max_bars_to_fill=max_bars_to_fill,
    )
    return _sim_to_dict(sim)


def refresh_record_shadow_sim(
    record: dict[str, Any],
    forward_bars: list[KlineBar],
    *,
    max_bars_to_fill: int = 40,
) -> dict[str, Any]:
    """Attach ``sim`` on each shadow scenario and ``production_sim`` on main decision."""
    meta = record.get("meta") or {}
    ms = int(meta.get("timestamp_local_ms") or 0)
    tf = str(meta.get("timeframe") or "15m")

    if forward_bars:
        # Only bars that OPENED after the decision may fill/exit it. Passing the whole recent
        # window would simulate the order on bars that existed before it was placed.
        # Bar timestamps are broker-server epoch, ``timestamp_local_ms`` is real UTC, so the
        # two are not comparable. Anchor on the record's own K1 (same time scale as the bars):
        # the decision is made during the bar after K1, so the first fully-forward bar opens
        # at K1 + 2 bar lengths.
        from pa_agent.data.datetime_ts import ts_open_to_ms

        tf_s = timeframe_to_seconds(tf) or 0
        kd = record.get("kline_data") or []
        k1_ms = 0
        try:
            k1_ms = int(ts_open_to_ms(float(kd[0]["ts_open"]))) if kd else 0
        except (KeyError, TypeError, ValueError, IndexError):
            k1_ms = 0
        if k1_ms and tf_s:
            start_ms = k1_ms + 2 * int(tf_s * 1000)
            fwd = [b for b in forward_bars if int(ts_open_to_ms(b.ts_open)) >= start_ms]
        else:
            fwd = []  # cannot anchor safely -> no forward bars rather than look-ahead
    else:
        asc = _bars_from_kline_dicts(record.get("kline_data") or [])
        fwd = _forward_after_ms(asc, ms, tf) if ms else []

    s2 = record.get("stage2_decision")
    if isinstance(s2, dict):
        record["production_sim"] = sim_decision_dict(s2, fwd, max_bars_to_fill=max_bars_to_fill)

    shadows = record.get("shadow_scenarios")
    if not isinstance(shadows, list):
        return record
    for lane in shadows:
        if not isinstance(lane, dict):
            continue
        dec = lane.get("stage2_decision")
        if isinstance(dec, dict):
            lane["sim"] = sim_decision_dict(dec, fwd, max_bars_to_fill=max_bars_to_fill)
    return record


def refresh_pending_file_sim(path: Path, forward_bars: list[KlineBar], **kwargs: Any) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("shadow sim skip %s: %s", path.name, exc)
        return False
    if not isinstance(data, dict):
        return False
    before = json.dumps(data.get("shadow_scenarios"), sort_keys=True)
    data = refresh_record_shadow_sim(data, forward_bars, **kwargs)
    after = json.dumps(data.get("shadow_scenarios"), sort_keys=True)
    if before == after and "production_sim" not in data:
        return False
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        logger.warning("shadow sim write failed %s: %s", path.name, exc)
        return False
    return True


def refresh_recent_pending_sims(
    pending_dir: Path,
    forward_bars: list[KlineBar],
    *,
    limit: int = 25,
    max_bars_to_fill: int = 40,
) -> int:
    if not pending_dir.is_dir():
        return 0
    files = sorted(
        (p for p in pending_dir.glob("*.json") if p.name != ".gitkeep"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:limit]
    n = 0
    for fp in files:
        if refresh_pending_file_sim(fp, forward_bars, max_bars_to_fill=max_bars_to_fill):
            n += 1
    return n