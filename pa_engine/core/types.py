"""Core value types shared by backtest and live."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

Side = Literal[1, -1]
EntryType = Literal["stop", "limit", "market"]


@dataclass
class BarFrame:
    """Closed bars, oldest first. All arrays share one length.

    ``ts`` is the bar OPEN time in real UTC epoch milliseconds. Prices are bid.
    ``spread`` is in price units (points already multiplied by point size).
    """

    ts: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    spread: np.ndarray
    tf_ms: int
    tick: float = 0.01
    ts_server: np.ndarray | None = None  # broker wall clock (ms); defines trading days

    def __len__(self) -> int:
        return int(self.ts.shape[0])

    def slice(self, start: int, stop: int) -> "BarFrame":
        return BarFrame(
            ts=self.ts[start:stop],
            open=self.open[start:stop],
            high=self.high[start:stop],
            low=self.low[start:stop],
            close=self.close[start:stop],
            volume=self.volume[start:stop],
            spread=self.spread[start:stop],
            tf_ms=self.tf_ms,
            tick=self.tick,
            ts_server=None if self.ts_server is None else self.ts_server[start:stop],
        )

    def index_at_or_after(self, ts_ms: int) -> int:
        return int(np.searchsorted(self.ts, ts_ms, side="left"))


@dataclass(slots=True)
class Zone:
    id: str
    kind: str  # swing_high | swing_low | prev_day_high | prev_day_low
    low: float
    high: float
    born_idx: int  # bar index from which the zone is known (no lookahead)
    sources: tuple[str, ...] = ()

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2.0

    @property
    def is_high_origin(self) -> bool:
        return self.kind in ("swing_high", "prev_day_high")


@dataclass(slots=True)
class Signal:
    id: str
    setup: str
    side: int  # +1 long, -1 short
    entry_type: str
    entry: float
    stop: float
    tp1: float
    tp_remote: float
    ts: int  # close time (UTC ms) of the signal bar = earliest fill bar open
    expires_ts: int  # orders may fill only on bars opening before this (UTC ms)
    zone_id: str | None = None
    meta: dict = field(default_factory=dict)

    @property
    def risk(self) -> float:
        return abs(self.entry - self.stop)


@dataclass(slots=True)
class Leg:
    frac: float
    tp: float
    closed: bool = False
    exit_price: float | None = None
    exit_idx: int | None = None
    exit_reason: str | None = None


@dataclass(slots=True)
class Position:
    id: str
    signal: Signal
    side: int
    fill_price: float
    fill_idx: int  # backtest bar index; -1 in live
    fill_ts: int  # open time (UTC ms) of the fill bar
    sl: float
    init_sl: float
    legs: list[Leg]
    tp1_done: bool = False
    best: float = 0.0  # most favourable price seen (bid for long, ask for short)
    worst: float = 0.0
    protected: bool = False  # pre-TP1 breakeven/lock already applied

    @property
    def open_frac(self) -> float:
        return sum(leg.frac for leg in self.legs if not leg.closed)

    @property
    def init_risk(self) -> float:
        return abs(self.fill_price - self.init_sl)


@dataclass(slots=True)
class Trade:
    trade_id: str
    signal_id: str
    setup: str
    side: int
    signal_ts: int
    entry_ts: int
    exit_ts: int
    entry: float
    init_sl: float
    exit_price: float  # fraction-weighted average exit
    r: float
    mae_r: float
    mfe_r: float
    bars_held: int
    exit_reason: str
    regime: str
    zone_id: str | None
    meta: dict = field(default_factory=dict)
