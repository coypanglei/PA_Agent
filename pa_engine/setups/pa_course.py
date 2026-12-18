"""PA 课程入场规则（方方土专题课）——全部默认关闭；``pa_course`` 里任何开关都没开时引擎行为与原来完全一致。

1a 位置：最近一段摆动的 50% 回调位(fib50)、三推楔形的第三推(wedge)，可作为 range_fade / failed_breakout 的额外区域
   (loc_mode="zone") 或只作为加仓条件 (loc_mode="bonus")。
1b 逆势单在强趋势里要求更严的信号K (strict_ct)。
2a 逆势反转只做第二次 (second_entry)：同方向、同一价位(±second_near_atr ATR)第一次反转信号只记下不下单，
   second_window 根内第二次出现才下单(H2/L2)，止损放到两次里更远的新高/新低之外。
3a range_fade 在区域边缘挂真正的 Limit 单 (rf_zone_limit)，宽止损；SimBroker 可要求价格穿过限价 N tick 才成交。
3b 过滤区间中部的大信号K (midbar_filter)。
所有判断只用 bar i 及以前（因果）。
"""
from __future__ import annotations

import numpy as np

from pa_engine.core.ids import stable_id
from pa_engine.core.types import BarFrame, Signal, Zone
from pa_engine.features.compute import Features


def pa_enabled(p) -> bool:
    c = p.pa_course
    return bool(c.fib50_zones or c.wedge_zones or c.strict_ct or c.second_entry or c.rf_zone_limit or c.midbar_filter)


def _recent_pivots(f: Features, i: int, lookback: int) -> tuple[list, list]:
    """Confirmed pivots (conf <= i) with idx >= i - lookback, most recent first: [(idx, conf, price), ...]."""
    piv = f.pivots
    hi = int(np.searchsorted(piv.conf, i, side="right"))
    highs, lows = [], []
    for k in range(hi - 1, -1, -1):
        j = int(piv.idx[k])
        if j < i - lookback:
            break
        (highs if piv.is_high[k] else lows).append((j, int(piv.conf[k]), float(piv.price[k])))
    return highs, lows


def location_levels(f: Features, i: int, c) -> list[tuple[str, float, int, int]]:
    """[(kind, level, pivot_idx, born_idx)]; kind *_low = support (longs), *_high = resistance (shorts)."""
    atr = float(f.atr[i])
    if not atr > 0:
        return []
    highs, lows = _recent_pivots(f, i, c.loc_lookback)
    out = []
    if c.fib50_zones and highs and lows:
        (jh, ch, ph), (jl, cl, pl) = highs[0], lows[0]
        if ph - pl >= c.fib_min_leg_atr * atr:
            lvl = (ph + pl) / 2.0
            if jh > jl:  # up-leg low->high: 50% pullback is support
                out.append(("fib50_low", lvl, jh, max(ch, cl)))
            else:  # down-leg: 50% rally is resistance
                out.append(("fib50_high", lvl, jl, max(ch, cl)))
    if c.wedge_zones:
        if len(highs) >= 3 and highs[0][2] > highs[1][2] > highs[2][2]:
            out.append(("wedge_high", highs[0][2], highs[0][0], highs[0][1]))
        if len(lows) >= 3 and lows[0][2] < lows[1][2] < lows[2][2]:
            out.append(("wedge_low", lows[0][2], lows[0][0], lows[0][1]))
    return out


def extra_zones(bars: BarFrame, f: Features, i: int, p) -> list[Zone]:
    c = p.pa_course
    if c.loc_mode != "zone" or not (c.fib50_zones or c.wedge_zones):
        return []
    w = max(c.loc_width_atr, 1e-9) * float(f.atr[i])
    out = []
    for kind, lvl, j, born in location_levels(f, i, c):
        if kind.startswith("fib50"):
            lo, hi = lvl - w / 2, lvl + w / 2
        elif kind == "wedge_high":
            lo, hi = lvl - w, lvl
        else:
            lo, hi = lvl, lvl + w
        zid = stable_id(kind, int(bars.ts[j]))
        out.append(Zone(id=zid, kind=kind, low=lo, high=hi, born_idx=born, sources=(zid,)))
    return out


def zone_limit_signals(ctx, i: int) -> list[Signal]:
    """3a: limit at the nearest zone edge (long at support top / short at resistance bottom), wide stop."""
    from pa_engine.setups.base import make_signal

    c, f, b = ctx.p.pa_course, ctx.f, ctx.bars
    sp = ctx.p.setups.range_fade
    regime = f.regime_name(i)
    if not sp.enabled or (sp.regimes and regime not in sp.regimes):
        return []
    atr = float(f.atr[i])
    close = float(b.close[i])
    ai = int(f.always_in[i])
    zones = ctx.zones(i)
    out: list[Signal] = []
    below = [z for z in zones if z.mid < close]
    above = [z for z in zones if z.mid >= close]
    if 1 in sp.sides and ai != -1 and below:
        z = max(below, key=lambda z: z.high)
        if 0 < close - z.high <= c.rl_approach_atr * atr:
            s = make_signal(ctx, setup="range_fade", side=1, i=i, entry=z.high, stop=z.low - c.rl_sl_buffer_atr * atr,
                            entry_type="limit", valid_bars=c.rl_valid_bars, zone_id=z.id,
                            extra={"zone_kind": z.kind, "pa_limit": True})
            if s:
                out.append(s)
    if -1 in sp.sides and ai != 1 and above:
        z = min(above, key=lambda z: z.low)
        if 0 < z.low - close <= c.rl_approach_atr * atr:
            s = make_signal(ctx, setup="range_fade", side=-1, i=i, entry=z.low, stop=z.high + c.rl_sl_buffer_atr * atr,
                            entry_type="limit", valid_bars=c.rl_valid_bars, zone_id=z.id,
                            extra={"zone_kind": z.kind, "pa_limit": True})
            if s:
                out.append(s)
    for s in out:
        s.meta["regime"] = regime
    return out


class PaCourseGate:
    """Per-engine state + checks run on every scanned signal before the engine's filters."""

    def __init__(self, p):
        self.p = p
        self.c = p.pa_course
        self._attempts: dict[int, list[tuple[int, float]]] = {1: [], -1: []}

    def _trend_dir(self, f: Features, i: int) -> int:
        c = self.c
        slope = float(np.nan_to_num(f.ema_slope_atr[i]))
        aef = float(f.above_ema_frac[i])
        up = slope >= c.strict_slope_atr and aef >= c.strict_side_frac
        dn = slope <= -c.strict_slope_atr and aef <= 1 - c.strict_side_frac
        if c.strict_trend_bars > 0:
            nb = ns = 0
            for k in range(i - 1, max(i - 1 - c.strict_trend_bars, -1), -1):
                nb += bool(f.bull_trend_bar[k]); ns += bool(f.bear_trend_bar[k])
            up = up or nb >= c.strict_trend_bars
            dn = dn or ns >= c.strict_trend_bars
        return 1 if up and not dn else (-1 if dn and not up else 0)

    def check(self, sig: Signal, bars: BarFrame, f: Features, i: int) -> str | None:
        c = self.c
        side = sig.side
        atr = float(f.atr[i])
        if c.midbar_filter and sig.setup in c.filter_setups and atr > 0 and i > c.midbar_lookback:
            hi = float(bars.high[i - c.midbar_lookback:i].max())
            lo = float(bars.low[i - c.midbar_lookback:i].min())
            if float(f.rng[i]) > c.midbar_atr * atr and hi > lo:
                pos = (float(bars.close[i]) - lo) / (hi - lo)
                if 1 / 3 < pos < 2 / 3:
                    return "pa_midbar"
        if c.strict_ct and sig.setup in c.filter_setups and self._trend_dir(f, i) == -side:
            cp = float(f.close_pos[i]) if side == 1 else 1.0 - float(f.close_pos[i])
            ok = cp >= c.strict_close_pos and float(f.body_ratio[i]) >= c.strict_body
            if c.strict_range_mult > 0 and i >= 3:
                ok = ok and float(f.rng[i]) >= c.strict_range_mult * float(np.mean(f.rng[i - 3:i]))
            if not ok:
                return "pa_strict_ct"
        if c.second_entry and sig.setup in c.second_setups and not sig.meta.get("pa_limit"):
            lo_i = max(0, i - 2)
            ext = float(bars.low[lo_i:i + 1].min()) if side == 1 else float(bars.high[lo_i:i + 1].max())
            att = [a for a in self._attempts[side] if i - c.second_window <= a[0] <= i - c.second_min_gap
                   and abs(a[1] - ext) <= c.second_near_atr * atr]
            book = [a for a in self._attempts[side] if a[0] >= i - c.second_window]
            if not any(a[0] == i and abs(a[1] - ext) < 1e-9 for a in book):
                book.append((i, ext))
            self._attempts[side] = book
            if not att:
                return "pa_first_entry"
            far = min([ext] + [a[1] for a in att]) if side == 1 else max([ext] + [a[1] for a in att])
            new_stop = far - side * c.second_stop_buffer_atr * atr
            if side * (sig.stop - new_stop) > 0:
                tick = bars.tick
                sig.stop = round(round(new_stop / tick) * tick, 10)
                risk = side * (sig.entry - sig.stop)
                ex = self.p.exits
                sig.tp1 = sig.entry + side * ex.tp1_r * risk
                sig.tp_remote = sig.entry + side * ex.tp_remote_r * risk
            sig.meta["pa_count"] = len(att) + 1  # 2 = H2 / L2
        if c.loc_mode == "bonus" and (c.fib50_zones or c.wedge_zones) and atr > 0:
            lo_i = max(0, i - 2)
            ext = float(bars.low[lo_i:i + 1].min()) if side == 1 else float(bars.high[lo_i:i + 1].max())
            want = "_low" if side == 1 else "_high"
            for kind, lvl, _, _ in location_levels(f, i, c):
                if kind.endswith(want) and abs(ext - lvl) <= c.loc_near_atr * atr:
                    sig.meta["risk_mult"] = max(float(sig.meta.get("risk_mult", 1.0)), c.loc_bonus_risk_mult)
                    sig.meta["pa_loc"] = kind
                    break
        return None
