"""Crash-safe live state (data/engine_state.json): one broker order per signal, day book."""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pa_engine.config import ROOT
from pa_engine.core.types import Signal

STATE_PATH = ROOT / "data" / "engine_state.json"


def _read_retry(path: Path, attempts: int = 20) -> str:
    for k in range(attempts):
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if k == attempts - 1:
                raise
            time.sleep(0.05)
    raise RuntimeError("unreachable")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for k in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, path)


@dataclass
class LiveTrade:
    """One signal = one broker order; at TP1 the engine closes ``partial_lots`` of it."""

    signal: dict
    lots: float
    partial_lots: float = 0.0
    order: int = 0
    position: int | None = None
    fill_price: float | None = None
    fill_ts: int | None = None
    init_sl: float | None = None
    tp1_done: bool = False
    protected: bool = False  # pre-TP1 breakeven/lock applied
    best: float | None = None  # most favourable bid (long) / ask (short) since fill
    send_state: str = "accepted"  # legacy records were saved after acceptance
    tp1_target_volume: float | None = None  # remaining volume after TP1, persisted before send
    tp1_close_requested: bool = False
    tp1_sl_pending: bool = False
    tp1_close_order: int = 0
    close_requested: bool = False
    close_order: int = 0
    close_reason: str | None = None

    @property
    def sig(self) -> Signal:
        return Signal(**self.signal)


@dataclass
class EngineState:
    trades: dict[str, LiveTrade] = field(default_factory=dict)
    book: dict = field(default_factory=lambda: {"day": -1, "realized_r": 0.0, "consecutive_losses": 0})
    last_bar_ts: int = 0
    completed_ids: list[str] = field(default_factory=list)
    account_key: str | None = None
    path: Path = STATE_PATH

    @classmethod
    def load(cls, path: Path = STATE_PATH) -> "EngineState":
        if not path.exists():
            return cls(path=path)
        d = json.loads(_read_retry(path))
        return cls(
            trades={k: LiveTrade(**v) for k, v in d.get("trades", {}).items()},
            book=d.get("book", {"day": -1, "realized_r": 0.0, "consecutive_losses": 0}),
            last_bar_ts=int(d.get("last_bar_ts", 0)),
            completed_ids=list(d.get("completed_ids", [])),
            account_key=d.get("account_key"),
            path=path,
        )

    def save(self) -> None:
        d = {"trades": {k: asdict(v) for k, v in self.trades.items()}, "book": self.book,
             "last_bar_ts": self.last_bar_ts, "completed_ids": self.completed_ids,
             "account_key": self.account_key}
        _atomic_write(self.path, json.dumps(d, indent=1))


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
