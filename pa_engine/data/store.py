"""Parquet bar store: data/history/<SYMBOL>_<TF>.parquet (+ <SYMBOL>_spec.json)."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from pa_engine.config import ROOT
from pa_engine.core.types import BarFrame
from pa_engine.data.file_lock import file_lock

HISTORY_DIR = ROOT / "data" / "history"

TF_MS = {"M1": 60_000, "M5": 300_000, "M15": 900_000, "M30": 1_800_000, "H1": 3_600_000, "H4": 14_400_000}

COLUMNS = ["ts", "ts_server", "open", "high", "low", "close", "volume", "spread"]


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str
    point: float = 0.01
    tick_size: float = 0.01
    tick_value: float = 1.0
    contract_size: float = 100.0
    volume_min: float = 0.01
    volume_step: float = 0.01
    volume_max: float = 100.0

    @property
    def money_per_price_per_lot(self) -> float:
        return self.tick_value / self.tick_size if self.tick_size > 0 else self.contract_size


def bars_path(symbol: str, tf: str, root: Path | None = None) -> Path:
    return (root or HISTORY_DIR) / f"{symbol}_{tf}.parquet"


def save_bars(df: pd.DataFrame, symbol: str, tf: str, root: Path | None = None) -> Path:
    """Atomically replace the snapshot. Read-modify-write callers hold file_lock.

    No lock is acquired here, avoiding nested locks in merge_save and sync_bars.
    """
    path = bars_path(symbol, tf, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    df = df[COLUMNS].sort_values("ts", kind="stable").drop_duplicates("ts", keep="last").reset_index(drop=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    df.to_parquet(tmp, index=False)
    for _ in range(40):
        try:
            tmp.replace(path)
            return path
        except PermissionError:
            time.sleep(0.25)
    tmp.replace(path)
    return path


def merge_save(df_new: pd.DataFrame, symbol: str, tf: str, root: Path | None = None) -> pd.DataFrame:
    """Merge under a process lock, with incoming rows winning duplicate timestamps.

    Unlike sync_bars (insert-only), this intentionally updates existing bars.
    """
    path = bars_path(symbol, tf, root)
    with file_lock(path):
        if path.exists():
            old = pd.read_parquet(path)
            df_new = pd.concat([old, df_new], ignore_index=True)
        save_bars(df_new, symbol, tf, root)
        return load_df(symbol, tf, root)


def load_df(symbol: str, tf: str, root: Path | None = None) -> pd.DataFrame:
    return pd.read_parquet(bars_path(symbol, tf, root))


def save_spec(spec: SymbolSpec, root: Path | None = None) -> None:
    path = (root or HISTORY_DIR) / f"{spec.symbol}_spec.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec.__dict__, indent=2), encoding="utf-8")


def load_spec(symbol: str, root: Path | None = None) -> SymbolSpec:
    path = (root or HISTORY_DIR) / f"{symbol}_spec.json"
    if not path.exists():
        return SymbolSpec(symbol=symbol)
    return SymbolSpec(**json.loads(path.read_text(encoding="utf-8")))


def frame_from_df(df: pd.DataFrame, tf: str, tick: float = 0.01) -> BarFrame:
    return BarFrame(
        ts=df["ts"].to_numpy(np.int64),
        open=df["open"].to_numpy(np.float64),
        high=df["high"].to_numpy(np.float64),
        low=df["low"].to_numpy(np.float64),
        close=df["close"].to_numpy(np.float64),
        volume=df["volume"].to_numpy(np.float64),
        spread=df["spread"].to_numpy(np.float64),
        tf_ms=TF_MS[tf],
        tick=tick,
        ts_server=df["ts_server"].to_numpy(np.int64) if "ts_server" in df else None,
    )


def load_frame(
    symbol: str,
    tf: str,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    root: Path | None = None,
) -> BarFrame:
    df = load_df(symbol, tf, root)
    if start_ms is not None:
        df = df[df["ts"] >= start_ms]
    if end_ms is not None:
        df = df[df["ts"] < end_ms]
    spec = load_spec(symbol, root)
    return frame_from_df(df.reset_index(drop=True), tf, tick=spec.tick_size)


def try_load_frame(symbol: str, tf: str, **kw) -> BarFrame | None:
    try:
        return load_frame(symbol, tf, **kw)
    except FileNotFoundError:
        return None
