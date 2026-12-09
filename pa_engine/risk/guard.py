"""Account guard in R units (1R = risk_pct of equity), shared by backtest and live."""
from __future__ import annotations

from dataclasses import dataclass

from pa_engine.config import RiskParams


@dataclass
class DayBook:
    day: int = -1
    realized_r: float = 0.0
    consecutive_losses: int = 0

    def roll(self, day: int) -> None:
        if day != self.day:
            self.day = day
            self.realized_r = 0.0
            self.consecutive_losses = 0

    def record(self, r: float) -> None:
        self.realized_r += r
        self.consecutive_losses = self.consecutive_losses + 1 if r < 0 else 0


def block_reason(rp: RiskParams, book: DayBook, *, open_risk_r: float, open_count: int,
                 new_risk_r: float = 1.0) -> str | None:
    """``new_risk_r`` is the candidate order's risk in R units (1.0 unless risk_basis="money")."""
    if open_count >= rp.max_concurrent:
        return "max_concurrent"
    if rp.risk_pct > 0 and book.realized_r <= -rp.max_daily_loss_pct / rp.risk_pct:
        return "daily_loss_limit"
    if rp.max_consecutive_losses > 0 and book.consecutive_losses >= rp.max_consecutive_losses:
        return "consecutive_losses"
    if rp.risk_pct > 0 and open_risk_r + new_risk_r > rp.max_total_risk_pct / rp.risk_pct + 1e-9:
        return "total_risk_limit"
    return None
