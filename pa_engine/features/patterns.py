"""Deterministic price-action pattern detectors (video rule reproduction).

All detectors are causal: every event is emitted only at the bar where the
information is confirmed.  Swing pivots reuse the engine convention
(pivot bar + swing_n = confirmation bar, see compute._pivots).

Patterns implemented here:
  * double_top / double_bottom (loose definition: two swing extremes near the
    same price, neckline = extreme low/high between them, confirmed by a CLOSE
    beyond the neckline, invalidated by a CLOSE beyond the second extreme)
  * neckline + measured-move target
  * breakout test (return to a breakout level after a close breakout)
  * wedge / triangle proxies (three pushes with converging boundaries)

These are descriptive structure detectors, not trade signals.  The PA Agent
prompt layer still decides tradability (direction gate / §9 / §10.3).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np

from pa_engine.features.compute import _pivots, _wilder_atr


@dataclass
class DoublePattern:
    kind: str                 # double_top | double_bottom
    first_idx: int            # pivot bar of first extreme
    second_idx: int           # pivot bar of second extreme
    second_conf_idx: int      # bar where second extreme is confirmed (causal)
    neckline_idx: int
    neckline: float
    first_price: float
    second_price: float
    height: float             # max extreme - neckline (positive)
    target: float             # measured move target
    break_idx: int | None     # first close beyond neckline (None = not yet)
    invalidated: bool         # close beyond second extreme before break
    tolerance_atr: float
    context_always_in: int    # engine always_in at second_conf (+1/-1/0)
    context_regime: str       # engine regime name at second_conf

    def as_dict(self) -> dict:
        return asdict(self)


def detect_double_patterns(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    *,
    atr: np.ndarray | None = None,
    swing_n: int = 3,
    tol_atr: float = 0.5,
    max_wait: int = 40,
    always_in: np.ndarray | None = None,
    regime: np.ndarray | None = None,
    regime_names: tuple[str, ...] = (),
) -> list[DoublePattern]:
    """Detect double top / double bottom events.

    Definition (loose, video E32):
      * two same-type swing pivots whose prices differ by <= tol_atr * ATR;
      * there is an opposite pivot (or low/high) between them -> neckline;
      * confirmation: first CLOSE beyond the neckline after the second extreme
        is confirmed;
      * invalidation: a CLOSE beyond the second extreme before the break;
      * target: neckline +/- (extreme - neckline).

    Only the first break after the second confirmation is reported.
    """
    h = np.asarray(high, float)
    l = np.asarray(low, float)
    c = np.asarray(close, float)
    n = len(h)
    if n < 2 * swing_n + 3:
        return []
    if atr is None:
        atr = _wilder_atr(h, l, c, 14)
    piv = _pivots(h, l, swing_n)
    if len(piv.idx) < 2:
        return []

    # pivot records sorted by confirmation bar (already sorted by conf in _pivots)
    idxs = piv.idx
    confs = piv.conf
    prices = piv.price
    is_high = piv.is_high

    events: list[DoublePattern] = []
    # walk consecutive same-type pivots; track the most recent pivot of each type
    last_high = None  # (idx, conf, price)
    last_low = None
    for k in range(len(idxs)):
        pi = int(idxs[k]); pc = int(confs[k]); pp = float(prices[k])
        if is_high[k]:
            if last_high is not None:
                # require an opposite pivot between the two highs (pivot positions)
                between_low = None
                for kk in range(last_high[0] + 1, k):
                    if not is_high[kk] and idxs[kk] > last_high[1] and idxs[kk] < pi:
                        between_low = (int(idxs[kk]), float(prices[kk]))
                        break
                if between_low is not None:
                    a = last_high[3]
                    a_i = last_high[1]
                    tol = tol_atr * float(atr[pc]) if np.isfinite(atr[pc]) else 0.0
                    if abs(pp - a) <= tol:
                        neck_idx = between_low[0]
                        neck = between_low[1]
                        # The neckline should be below both highs; guard.
                        if neck < min(a, pp):
                            # first close beyond neckline after confirmation, and
                            # invalidation by close above max(a, pp)
                            break_idx = None
                            invalidated = False
                            end = min(n, pc + max_wait + 1)
                            for t in range(pc, end):
                                if c[t] > max(a, pp):
                                    invalidated = True
                                    break
                                if c[t] < neck:
                                    break_idx = t
                                    break
                            ctx_ai = int(always_in[pc]) if always_in is not None else 0
                            ctx_reg = regime_names[int(regime[pc])] if (regime is not None and regime_names) else ""
                            events.append(DoublePattern(
                                kind="double_top",
                                first_idx=int(a_i), second_idx=int(pi),
                                second_conf_idx=int(pc), neckline_idx=int(neck_idx),
                                neckline=float(neck), first_price=float(a), second_price=float(pp),
                                height=float(max(a, pp) - neck),
                                target=float(neck - (max(a, pp) - neck)),
                                break_idx=break_idx, invalidated=invalidated,
                                tolerance_atr=float(tol_atr),
                                context_always_in=ctx_ai, context_regime=ctx_reg,
                            ))
            last_high = (k, int(pi), int(pc), float(pp))
        else:
            if last_low is not None:
                between_high = None
                for kk in range(last_low[0] + 1, k):
                    if is_high[kk] and idxs[kk] > last_low[1] and idxs[kk] < pi:
                        between_high = (int(idxs[kk]), float(prices[kk]))
                        break
                if between_high is not None:
                    a = last_low[3]
                    a_i = last_low[1]
                    tol = tol_atr * float(atr[pc]) if np.isfinite(atr[pc]) else 0.0
                    if abs(pp - a) <= tol:
                        neck_idx = between_high[0]
                        neck = between_high[1]
                        if neck > max(a, pp):
                            break_idx = None
                            invalidated = False
                            end = min(n, pc + max_wait + 1)
                            for t in range(pc, end):
                                if c[t] < min(a, pp):
                                    invalidated = True
                                    break
                                if c[t] > neck:
                                    break_idx = t
                                    break
                            ctx_ai = int(always_in[pc]) if always_in is not None else 0
                            ctx_reg = regime_names[int(regime[pc])] if (regime is not None and regime_names) else ""
                            events.append(DoublePattern(
                                kind="double_bottom",
                                first_idx=int(a_i), second_idx=int(pi),
                                second_conf_idx=int(pc), neckline_idx=int(neck_idx),
                                neckline=float(neck), first_price=float(a), second_price=float(pp),
                                height=float(neck - min(a, pp)),
                                target=float(neck + (neck - min(a, pp))),
                                break_idx=break_idx, invalidated=invalidated,
                                tolerance_atr=float(tol_atr),
                                context_always_in=ctx_ai, context_regime=ctx_reg,
                            ))
            last_low = (k, int(pi), int(pc), float(pp))
    return events


@dataclass
class BreakoutTest:
    direction: int            # +1 upside breakout, -1 downside
    breakout_idx: int
    level: float              # prior N-bar extreme (breakout level)
    test_idx: int | None      # first bar returning to the level (within tol)
    bars_to_test: int | None
    retest_then_continue: bool | None  # after test, close back beyond level


def detect_breakout_tests(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    *,
    lookback: int = 20,
    atr: np.ndarray | None = None,
    tol_atr: float = 0.15,
    max_bars: int = 10,
) -> list[BreakoutTest]:
    """Close breakout of the prior N-bar extreme, then a return to that level."""
    h = np.asarray(high, float)
    l = np.asarray(low, float)
    c = np.asarray(close, float)
    n = len(h)
    if n < lookback + max_bars + 2:
        return []
    if atr is None:
        atr = _wilder_atr(h, l, c, 14)
    out: list[BreakoutTest] = []
    for t in range(lookback, n - 1):
        prev_hi = float(h[t - lookback:t].max())
        prev_lo = float(l[t - lookback:t].min())
        a = float(atr[t]) if np.isfinite(atr[t]) else 0.0
        if c[t] > prev_hi and c[t - 1] <= prev_hi:
            level = prev_hi
            test_idx = None
            for k in range(t + 1, min(n, t + max_bars + 1)):
                if l[k] <= level + tol_atr * a:
                    test_idx = k
                    break
            cont = None
            if test_idx is not None and test_idx + 1 < n:
                cont = bool(c[min(n - 1, test_idx + 2)] > level)
            out.append(BreakoutTest(1, t, level, test_idx,
                                    (test_idx - t) if test_idx is not None else None, cont))
        if c[t] < prev_lo and c[t - 1] >= prev_lo:
            level = prev_lo
            test_idx = None
            for k in range(t + 1, min(n, t + max_bars + 1)):
                if h[k] >= level - tol_atr * a:
                    test_idx = k
                    break
            cont = None
            if test_idx is not None and test_idx + 1 < n:
                cont = bool(c[min(n - 1, test_idx + 2)] < level)
            out.append(BreakoutTest(-1, t, level, test_idx,
                                    (test_idx - t) if test_idx is not None else None, cont))
    return out


def wedge_triangle_proxy(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    *,
    swing_n: int = 3,
    atr: np.ndarray | None = None,
    max_pivots: int = 3,
) -> list[dict]:
    """Objective proxy for wedge / triangle from the last 3 swing highs/lows.

    This is intentionally a *proxy*: it only checks monotonic highs/lows and
    boundary convergence.  It is not used for trade decisions.
    """
    h = np.asarray(high, float); l = np.asarray(low, float); c = np.asarray(close, float)
    n = len(h)
    if n < 2 * swing_n + 5:
        return []
    piv = _pivots(h, l, swing_n)
    if len(piv.idx) < 4:
        return []
    highs = [(int(i), float(p)) for i, p, ih in zip(piv.idx, piv.price, piv.is_high) if ih]
    lows = [(int(i), float(p)) for i, p, ih in zip(piv.idx, piv.price, piv.is_high) if not ih]
    if len(highs) < max_pivots or len(lows) < max_pivots:
        return []
    hs = highs[-max_pivots:]
    ls = lows[-max_pivots:]
    h_inc = all(hs[i][1] > hs[i - 1][1] for i in range(1, max_pivots))
    h_dec = all(hs[i][1] < hs[i - 1][1] for i in range(1, max_pivots))
    l_inc = all(ls[i][1] > ls[i - 1][1] for i in range(1, max_pivots))
    l_dec = all(ls[i][1] < ls[i - 1][1] for i in range(1, max_pivots))
    # slopes (price per bar)
    hs_slope = (hs[-1][1] - hs[0][1]) / max(1, hs[-1][0] - hs[0][0])
    ls_slope = (ls[-1][1] - ls[0][1]) / max(1, ls[-1][0] - ls[0][0])
    converging = (h_dec and l_inc)  # symmetrical triangle
    wedge_up = h_inc and l_inc and hs_slope < ls_slope
    wedge_down = h_dec and l_dec and hs_slope > ls_slope
    if not (converging or wedge_up or wedge_down):
        return []
    kind = "symmetrical_triangle" if converging else ("rising_wedge" if wedge_up else "falling_wedge")
    last = max(hs[-1][0], ls[-1][0])
    return [{"kind": kind, "last_idx": int(last), "high_slope": float(hs_slope),
             "low_slope": float(ls_slope), "n_highs": len(hs), "n_lows": len(ls)}]
