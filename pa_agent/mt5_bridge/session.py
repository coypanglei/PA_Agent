"""MT5 terminal session (TMGM path, symbol select)."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from pa_agent.data.mt5_link import Mt5Link

logger = logging.getLogger(__name__)

DEFAULT_TERMINAL_EXE = r"C:\Program Files\TMGM MT5 Terminal\terminal64.exe"


@dataclass
class Mt5Session:
    terminal_path: str = DEFAULT_TERMINAL_EXE
    _link: Mt5Link = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._link = Mt5Link(terminal_path=self.terminal_path)

    def connect(self) -> None:
        self._link.ensure(force_reinit=False)
        import MetaTrader5 as mt5  # type: ignore[import]

        info = mt5.terminal_info()
        if info:
            logger.info("MT5 connected: %s build=%s", info.name, info.build)

    def disconnect(self) -> None:
        self._link.shutdown()

    def ensure_symbol(self, symbol: str) -> Any:
        sym = (symbol or "").strip()
        if not sym:
            raise ValueError("symbol required")
        self._link.ensure(force_reinit=False)
        import MetaTrader5 as mt5  # type: ignore[import]

        if not mt5.symbol_select(sym, True):
            raise RuntimeError(f"symbol_select failed for {sym}: {mt5.last_error()}")
        info = mt5.symbol_info(sym)
        if info is None:
            raise RuntimeError(f"symbol_info missing for {sym}")
        return info
