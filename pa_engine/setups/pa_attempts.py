"""PA p13: leave on the second counter-attempt after the trade is on."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from pa_engine.config import ExitParams
from pa_engine.core.types import Position
from pa_engine.features.compute import Features


@dataclass
class AttemptTracker:
    min_body: float = 0.4
    cp_edge: float = 0.35

    def attempts(self, pos: Position, f: Features, i: int) -> int:
        start = max(int(pos.fill_idx), 0) + 1
        if i < start:
            return 0
        side = pos.side
        cp = np.asarray(f.close_pos, float)
        br = np.asarray(f.body_ratio, float)
        bear = np.asarray(f.bear_trend_bar, bool)
        bull = np.asarray(f.bull_trend_bar, bool)
        opp = bear if side == 1 else bull
        n = 0
        prev = False
        for k in range(start, i + 1):
            strong = bool(opp[k]) and float(br[k]) >= self.min_body and (
                float(cp[k]) <= self.cp_edge if side == 1 else float(cp[k]) >= 1.0 - self.cp_edge)
            if strong and not prev:
                n += 1
            prev = strong
        return n


def should_exit(pos: Position, f: Features, i: int, ex: ExitParams, tracker: AttemptTracker) -> bool:
    if pos.tp1_done:
        return False
    max_att = float(getattr(ex, "second_attempt_max", 0) or 0)
    if max_att <= 0:
        return False
    return tracker.attempts(pos, f, i) >= max_att
