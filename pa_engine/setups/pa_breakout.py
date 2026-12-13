"""PA true-breakout confirmation filters (course p36 #7, p16, p42).

p36 #7: a real breakout has two marks --
  1. the close sits OUTSIDE the box high/low (wicks inside the box do not count);
  2. it is followed by a good follow-through bar (decent body, closing in the
     lower/upper half for shorts/longs).
When both hold the breakout succeeds >= 70% of the time.

v038's failed_breakout fades any pierce-and-return within max_bars without ever
asking how the breakout itself looked, so it happily fades breakouts that already
carried a true-breakout signature. These filters reject exactly those.
"""
from __future__ import annotations

import numpy as np

from pa_engine.config import Params
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx


class TrueBreakoutGuard:
    """Do not fade a pierce that already looked like a real breakout (p36 #7)."""

    def __init__(self, p: Params, *, follow_body: float = 0.5, follow_close: float = 0.5,
                 require_follow: bool = True):
        self.follow_body = follow_body
        self.follow_close = follow_close
        self.require_follow = require_follow

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup != "failed_breakout":
            return None
        b, f = ctx.bars, ctx.f
        k = ctx.p.setups.failed_breakout.max_bars
        if i - k < 0:
            return None
        o = np.asarray(b.open, float)
        c = np.asarray(b.close, float)
        h = np.asarray(b.high, float)
        l = np.asarray(b.low, float)
        br = np.asarray(f.body_ratio, float)
        cp = np.asarray(f.close_pos, float)
        # The pierce leg is bars (i-k+1 .. i); look at the bar that made the extreme.
        if sig.side == -1:
            seg = slice(i - k + 1, i + 1)
            j = i - k + 1 + int(np.argmax(h[seg]))
            broke_out = c[j] > o[j] and cp[j] >= self.follow_close and br[j] >= self.follow_body
            if not broke_out:
                return None
            if not self.require_follow:
                return "true_breakout_signature"
            # Follow-through: the bar after the extreme keeps the close outside.
            nxt = min(j + 1, i - 1)
            if nxt > j and c[nxt] > o[nxt] and br[nxt] >= self.follow_body:
                return "true_breakout_signature"
            return None
        seg = slice(i - k + 1, i + 1)
        j = i - k + 1 + int(np.argmin(l[seg]))
        broke_out = c[j] < o[j] and cp[j] <= 1.0 - self.follow_close and br[j] >= self.follow_body
        if not broke_out:
            return None
        if not self.require_follow:
            return "true_breakout_signature"
        nxt = min(j + 1, i - 1)
        if nxt > j and c[nxt] < o[nxt] and br[nxt] >= self.follow_body:
            return "true_breakout_signature"
        return None


class ReversalBarQuality:
    """p03 #3: the bar that reclaims the level must close strongly back inside."""

    def __init__(self, p: Params, *, min_close: float = 0.6, min_body: float = 0.3):
        self.min_close = min_close
        self.min_body = min_body

    def __call__(self, sig: Signal, ctx: Ctx, i: int) -> str | None:
        if sig.setup != "failed_breakout":
            return None
        f = ctx.f
        cp = float(f.close_pos[i])
        br = float(f.body_ratio[i])
        side_cp = cp if sig.side == 1 else 1.0 - cp
        if side_cp < self.min_close or br < self.min_body:
            return "reversal_bar_weak"
        return None
