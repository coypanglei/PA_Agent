"""Download closed bars from a running MT5 terminal into the parquet store."""
from __future__ import annotations

import logging
import time

import numpy as np
import pandas as pd

from pa_engine.data.server_time import ny_close_offset_hours_utc, server_ms_to_utc_ms
from pa_engine.data.store import SymbolSpec, merge_save, save_spec

logger = logging.getLogger(__name__)

_MAX_CHUNK = 99_999


def _tf_const(mt5, tf: str) -> int:
    return getattr(mt5, f"TIMEFRAME_{tf}")


def rates_to_df(rates: np.ndarray, point: float, *, drop_forming: bool = True) -> pd.DataFrame:
    """MT5 rates (ascending, last row = forming bar) -> store columns."""
    if rates is None or len(rates) == 0:
        return pd.DataFrame(columns=["ts", "ts_server", "open", "high", "low", "close", "volume", "spread"])
    if drop_forming:
        rates = rates[:-1]
    server_ms = rates["time"].astype(np.int64) * 1000
    return pd.DataFrame(
        {
            "ts": server_ms_to_utc_ms(server_ms),
            "ts_server": server_ms,
            "open": rates["open"].astype(float),
            "high": rates["high"].astype(float),
            "low": rates["low"].astype(float),
            "close": rates["close"].astype(float),
            "volume": rates["tick_volume"].astype(float),
            "spread": rates["spread"].astype(float) * point,
        }
    )


def check_server_offset(mt5, symbol: str) -> tuple[int, int | None]:
    """(rule offset, observed offset from a fresh tick or None when market is closed)."""
    now_ms = int(time.time() * 1000)
    rule = ny_close_offset_hours_utc(now_ms)
    tick = mt5.symbol_info_tick(symbol)
    if tick is None or abs(tick.time * 1000 - now_ms - rule * 3_600_000) > 30 * 60_000:
        return rule, None
    return rule, int(round((tick.time * 1000 - now_ms) / 3_600_000))


def fetch_symbol_spec(mt5, symbol: str) -> SymbolSpec:
    s = mt5.symbol_info(symbol)
    return SymbolSpec(
        symbol=symbol,
        point=float(s.point),
        tick_size=float(s.trade_tick_size),
        tick_value=float(s.trade_tick_value),
        contract_size=float(s.trade_contract_size),
        volume_min=float(s.volume_min),
        volume_step=float(s.volume_step),
        volume_max=float(s.volume_max),
    )


def fetch_and_store(symbol: str, timeframes: list[str]) -> dict[str, pd.DataFrame]:
    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(symbol, True)
        rule, observed = check_server_offset(mt5, symbol)
        if observed is not None and observed != rule:
            raise RuntimeError(f"server offset mismatch: rule={rule}h observed={observed}h; fix server_time.py")
        spec = fetch_symbol_spec(mt5, symbol)
        save_spec(spec)
        out: dict[str, pd.DataFrame] = {}
        for tf in timeframes:
            rates = mt5.copy_rates_from_pos(symbol, _tf_const(mt5, tf), 0, _MAX_CHUNK)
            if rates is None:
                raise RuntimeError(f"copy_rates_from_pos {tf} failed: {mt5.last_error()}")
            df = merge_save(rates_to_df(rates, spec.point), symbol, tf)
            logger.info("%s %s: %d bars stored", symbol, tf, len(df))
            out[tf] = df
        return out
    finally:
        mt5.shutdown()
