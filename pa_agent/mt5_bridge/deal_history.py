"""Realized-trade facts from MT5 deal history (fills, exits, PnL).

MT5 timestamps (``deal.time``, ``tick.time``) are *broker-server epoch seconds*, i.e. real UTC
plus the server's UTC offset (TMGM is UTC+2/+3). Never compare them with ``time.time()``
directly; use :func:`server_offset_seconds`.

The summarisation functions are pure (they take deal-like objects) so they can be unit tested
without a terminal.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

logger = logging.getLogger(__name__)

# MetaTrader5 constants (stable numeric values; avoids importing the module in pure code).
DEAL_TYPE_BUY = 0
DEAL_TYPE_SELL = 1
DEAL_ENTRY_IN = 0
DEAL_ENTRY_OUT = 1
DEAL_ENTRY_INOUT = 2
DEAL_ENTRY_OUT_BY = 3

DEAL_REASON_NAMES = {
    0: "client",
    1: "mobile",
    2: "web",
    3: "expert",
    4: "sl",
    5: "tp",
    6: "stop_out",
    7: "rollover",
    8: "vmargin",
    9: "split",
}


def server_offset_seconds(symbol: str | None = None) -> int:
    """Broker server offset from UTC in seconds, rounded to whole hours (0 when unknown)."""
    try:
        import MetaTrader5 as mt5  # type: ignore[import]

        tick = mt5.symbol_info_tick(symbol) if symbol else None
        if tick is None or not getattr(tick, "time", 0):
            return 0
        raw = float(tick.time) - time.time()
        # A stale tick (weekend) is still an integer number of hours behind: only trust
        # the hour component of the difference modulo one day.
        raw = ((raw + 12 * 3600) % (24 * 3600)) - 12 * 3600
        return int(round(raw / 3600.0)) * 3600
    except Exception:  # noqa: BLE001
        return 0


def utc_iso_to_server_ts(iso: str | None, offset_s: int) -> int | None:
    if not iso:
        return None
    try:
        raw = str(iso).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp()) + int(offset_s)
    except ValueError:
        return None


def fetch_deals_since(server_ts_from: int, offset_s: int) -> list[Any]:
    """All deals whose (server-scale) time is >= ``server_ts_from``."""
    import MetaTrader5 as mt5  # type: ignore[import]

    # history_deals_get takes datetimes; give it a generous UTC window then filter precisely.
    start = datetime.fromtimestamp(server_ts_from - offset_s - 6 * 3600, tz=timezone.utc)
    end = datetime.now(timezone.utc) + timedelta(days=2)
    deals = mt5.history_deals_get(start.replace(tzinfo=None), end.replace(tzinfo=None))
    if deals is None:
        return []
    return [d for d in deals if int(getattr(d, "time", 0)) >= int(server_ts_from)]


def _is_trade_deal(d: Any) -> bool:
    return int(getattr(d, "type", -1)) in (DEAL_TYPE_BUY, DEAL_TYPE_SELL)


def _net(d: Any) -> float:
    return (
        float(getattr(d, "profit", 0.0) or 0.0)
        + float(getattr(d, "commission", 0.0) or 0.0)
        + float(getattr(d, "swap", 0.0) or 0.0)
        + float(getattr(d, "fee", 0.0) or 0.0)
    )


def summarize_deals(
    deals: Iterable[Any],
    *,
    magic: int,
    symbol: str,
    is_buy: bool,
    entry: float,
    stop: float,
) -> dict[str, Any]:
    """Collapse the deals of one plan (same magic+symbol) into a one-row outcome."""
    mine = [
        d
        for d in deals
        if _is_trade_deal(d)
        and int(getattr(d, "magic", -1)) == int(magic)
        and str(getattr(d, "symbol", "")) == symbol
    ]
    mine.sort(key=lambda d: int(getattr(d, "time", 0)))
    ins = [d for d in mine if int(getattr(d, "entry", -1)) == DEAL_ENTRY_IN]
    outs = [
        d
        for d in mine
        if int(getattr(d, "entry", -1)) in (DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT, DEAL_ENTRY_OUT_BY)
    ]
    if not ins:
        return {"status": "never_filled", "filled": False, "net": 0.0}

    vol_in = sum(float(d.volume) for d in ins)
    fill_px = sum(float(d.price) * float(d.volume) for d in ins) / vol_in if vol_in > 0 else None
    out: dict[str, Any] = {
        "filled": True,
        "fill_price": round(fill_px, 5) if fill_px is not None else None,
        "volume_in": round(vol_in, 8),
        "fill_server_ts": int(ins[0].time),
        "slippage_vs_plan": (
            round(float(fill_px) - float(entry), 5) if fill_px is not None else None
        ),
    }
    if not outs:
        out.update(status="open_or_unknown", net=round(sum(_net(d) for d in ins), 2))
        return out

    vol_out = sum(float(d.volume) for d in outs)
    exit_px = sum(float(d.price) * float(d.volume) for d in outs) / vol_out if vol_out > 0 else None
    gross = sum(float(getattr(d, "profit", 0.0) or 0.0) for d in outs)
    net = sum(_net(d) for d in mine)
    risk_px = abs(float(entry) - float(stop))
    r_mult = None
    if exit_px is not None and fill_px is not None and risk_px > 0:
        move = (exit_px - fill_px) if is_buy else (fill_px - exit_px)
        r_mult = round(move / risk_px, 3)
    reasons = [DEAL_REASON_NAMES.get(int(getattr(d, "reason", -1)), str(getattr(d, "reason", "?"))) for d in outs]
    out.update(
        status="closed" if vol_out + 1e-9 >= vol_in else "partially_closed",
        volume_out=round(vol_out, 8),
        exit_price=round(exit_px, 5) if exit_px is not None else None,
        exit_server_ts=int(outs[-1].time),
        gross_profit=round(gross, 2),
        net=round(net, 2),
        r_multiple_avg_exit=r_mult,
        exit_reasons=reasons,
        final_exit_reason=reasons[-1] if reasons else None,
        n_exit_deals=len(outs),
    )
    return out


def realized_today(
    deals: Iterable[Any],
    *,
    magics: Iterable[int],
    server_day_start_ts: int,
) -> tuple[float, list[float]]:
    """(net realized PnL today, per-closed-position PnLs oldest->newest) for the given magics.

    Entry deals carry commission only; exits carry profit. Grouping by ``position_id`` turns
    them into one result per position so "consecutive losses" counts trades, not deals.
    """
    wanted = {int(m) for m in magics}
    by_pos: dict[int, list[Any]] = {}
    for d in deals:
        if not _is_trade_deal(d):
            continue
        if int(getattr(d, "magic", -1)) not in wanted:
            continue
        if int(getattr(d, "time", 0)) < int(server_day_start_ts):
            continue
        by_pos.setdefault(int(getattr(d, "position_id", 0) or 0), []).append(d)
    total = 0.0
    closed: list[tuple[int, float]] = []
    for _pid, ds in by_pos.items():
        net = sum(_net(d) for d in ds)
        total += net
        has_out = any(
            int(getattr(d, "entry", -1)) in (DEAL_ENTRY_OUT, DEAL_ENTRY_INOUT, DEAL_ENTRY_OUT_BY)
            for d in ds
        )
        if has_out:
            closed.append((max(int(d.time) for d in ds), net))
    closed.sort(key=lambda x: x[0])
    return round(total, 2), [round(p, 2) for _t, p in closed]


def consecutive_losses(pnls: list[float]) -> int:
    n = 0
    for p in reversed(pnls):
        if p < 0:
            n += 1
        else:
            break
    return n


def summarize_plan_from_mt5(plan: Any) -> dict[str, Any] | None:
    """Fetch deals for ``plan`` from the connected terminal and summarise (None on failure)."""
    try:
        offset = server_offset_seconds(plan.symbol)
        since = utc_iso_to_server_ts(getattr(plan, "created_at", None), offset)
        if since is None:
            since = int(time.time()) + offset - 3 * 24 * 3600
        deals = fetch_deals_since(since - 120, offset)
        summary = summarize_deals(
            deals,
            magic=int(plan.magic),
            symbol=str(plan.symbol),
            is_buy=bool(plan.is_buy),
            entry=float(plan.entry),
            stop=float(plan.stop),
        )
        summary["server_offset_s"] = offset
        return summary
    except Exception as exc:  # noqa: BLE001
        logger.warning("summarize_plan_from_mt5 failed: %s", exc)
        return None
