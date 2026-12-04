"""Pull a date window of closed bars from the running MT5 terminal."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from pa_agent.data.base import KlineBar, normalize_kline_bar
from pa_agent.data.mt5 import _TF_MAP
from pa_agent.mt5_bridge.ipc_lock import mt5_ipc_lock


def _broker_offset_seconds(mt5, symbol: str) -> tuple[int, str]:
    """MT5 bar `time` is broker wall-clock packed as a UTC timestamp.

    CSV record times are the machine clock. Subtract this offset so a decision
    lines up with the bar that had actually closed.
    """
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return 0, "没有报价，未做时钟校正"
    raw = int(tick.time) - int(time.time())
    if abs(raw) > 6 * 3600:
        return 0, "报价时间偏离过大，未做时钟校正"
    offset = int(round(raw / 1800.0) * 1800)
    hours = offset / 3600
    if offset == 0:
        return 0, "经纪商时间与本机一致"
    return offset, f"经纪商时间比本机快 {hours:.1f} 小时，K 线已按本机时钟对齐"


def fetch_mt5_bars(
    symbol: str,
    timeframe: str,
    start_local: datetime,
    end_local: datetime,
    *,
    terminal_path: str,
) -> tuple[list[KlineBar], str]:
    """Return oldest-first closed bars. `start_local` / `end_local` are naive local times."""
    try:
        import MetaTrader5 as mt5  # type: ignore[import]
    except ImportError as exc:
        raise RuntimeError("未安装 MetaTrader5") from exc

    tf_name = _TF_MAP.get(timeframe)
    if not tf_name:
        raise RuntimeError(f"不支持的周期 {timeframe}")
    tf_const = getattr(mt5, tf_name)

    local_tz = datetime.now().astimezone().tzinfo or timezone.utc
    start = start_local.replace(tzinfo=local_tz).astimezone(timezone.utc) - timedelta(days=2)
    end = end_local.replace(tzinfo=local_tz).astimezone(timezone.utc) + timedelta(days=2)

    with mt5_ipc_lock(timeout_s=40):
        if not mt5.initialize(path=terminal_path or None):
            err = mt5.last_error()
            raise RuntimeError(f"MT5 初始化失败: {err}")
        try:
            mt5.symbol_select(symbol, True)
            offset, note = _broker_offset_seconds(mt5, symbol)
            rates = mt5.copy_rates_range(symbol, tf_const, start, end)
            if rates is None or len(rates) == 0:
                raise RuntimeError(f"MT5 没有返回 {symbol} {timeframe} 的 K 线: {mt5.last_error()}")
        finally:
            mt5.shutdown()

    bars: list[KlineBar] = []
    for rate in rates:
        ts_ms = (int(rate["time"]) - offset) * 1000
        try:
            vol = float(rate["tick_volume"])
        except (ValueError, KeyError, TypeError):
            vol = 0.0
        bars.append(
            normalize_kline_bar(
                KlineBar(
                    seq=len(bars) + 1,
                    ts_open=ts_ms,
                    open=float(rate["open"]),
                    high=float(rate["high"]),
                    low=float(rate["low"]),
                    close=float(rate["close"]),
                    volume=vol,
                    closed=True,
                )
            )
        )
    bars.sort(key=lambda b: int(b.ts_open))
    return bars, note
