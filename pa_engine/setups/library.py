"""v001 setups. Each scanner looks at closed bar i and returns signals for bar i+1.

All decisions use only bars <= i (features are causal; zones carry born_idx).
"""
from __future__ import annotations

from typing import Callable

from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx, make_signal
from pa_engine.zones.build import zones_at


def trend_pullback(ctx: Ctx, i: int) -> list[Signal]:
    """H2 / L2: with-trend signal bar after the (min_count-1)-th pullback leg."""
    sp = ctx.p.setups.trend_pullback
    f, b = ctx.f, ctx.bars
    atr = float(f.atr[i])
    tick = b.tick
    out: list[Signal] = []
    if 1 in sp.sides and f.always_in[i] == 1 and f.bull_signal[i] and f.h_in_pullback[i] and f.h_count[i] >= sp.min_count - 1:
        pb_low = float(f.h_pullback_low[i])
        if not sp.require_ema_touch or pb_low <= f.ema[i] + sp.ema_touch_atr * atr:
            s = make_signal(
                ctx, setup="trend_pullback", side=1, i=i,
                entry=float(b.high[i]) + tick, stop=min(float(b.low[i]), pb_low) - tick,
                valid_bars=sp.entry_valid_bars, extra={"count": int(f.h_count[i]) + 1},
            )
            if s:
                out.append(s)
    if -1 in sp.sides and f.always_in[i] == -1 and f.bear_signal[i] and f.l_in_pullback[i] and f.l_count[i] >= sp.min_count - 1:
        pb_high = float(f.l_pullback_high[i])
        if not sp.require_ema_touch or pb_high >= f.ema[i] - sp.ema_touch_atr * atr:
            s = make_signal(
                ctx, setup="trend_pullback", side=-1, i=i,
                entry=float(b.low[i]) - tick, stop=max(float(b.high[i]), pb_high) + tick,
                valid_bars=sp.entry_valid_bars, extra={"count": int(f.l_count[i]) + 1},
            )
            if s:
                out.append(s)
    return out


def range_fade(ctx: Ctx, i: int) -> list[Signal]:
    """Fade a zone touch with a reversal signal bar (range regime)."""
    sp = ctx.p.setups.range_fade
    f, b = ctx.f, ctx.bars
    atr = float(f.atr[i])
    tick = b.tick
    h, l, c = float(b.high[i]), float(b.low[i]), float(b.close[i])
    out: list[Signal] = []
    for z in ctx.zones(i):
        if -1 in sp.sides and f.bear_signal[i] and h >= z.low and c <= z.high and z.mid >= c:
            entry = l - tick if sp.entry_mode == "stop" else c
            s = make_signal(
                ctx, setup="range_fade", side=-1, i=i, entry=entry,
                stop=max(h, z.high) + sp.sl_buffer_atr * atr, entry_type=sp.entry_mode,
                valid_bars=sp.entry_valid_bars, zone_id=z.id, extra={"zone_kind": z.kind},
            )
            if s:
                out.append(s)
        if 1 in sp.sides and f.bull_signal[i] and l <= z.high and c >= z.low and z.mid < c:
            entry = h + tick if sp.entry_mode == "stop" else c
            s = make_signal(
                ctx, setup="range_fade", side=1, i=i, entry=entry,
                stop=min(l, z.low) - sp.sl_buffer_atr * atr, entry_type=sp.entry_mode,
                valid_bars=sp.entry_valid_bars, zone_id=z.id, extra={"zone_kind": z.kind},
            )
            if s:
                out.append(s)
    return out[:2]


def failed_breakout(ctx: Ctx, i: int) -> list[Signal]:
    """Price pierces a zone, then closes back inside within max_bars: trade the reversal."""
    sp = ctx.p.setups.failed_breakout
    f, b = ctx.f, ctx.bars
    atr = float(f.atr[i])
    tick = b.tick
    k = sp.max_bars
    if i - k < 0:
        return []
    c, o = float(b.close[i]), float(b.open[i])
    before = float(b.close[i - k])
    out: list[Signal] = []
    for z in ctx.zones(i):
        if z.born_idx > i - k:
            continue
        if -1 in sp.sides and c < o and c < z.high and before < z.high:
            ext = float(b.high[i - k + 1 : i + 1].max())
            if ext >= z.high + sp.min_pierce_atr * atr:
                s = make_signal(
                    ctx, setup="failed_breakout", side=-1, i=i, entry=float(b.low[i]) - tick,
                    stop=ext + sp.sl_buffer_atr * atr, valid_bars=sp.entry_valid_bars,
                    zone_id=z.id, extra={"zone_kind": z.kind},
                )
                if s:
                    out.append(s)
        if 1 in sp.sides and c > o and c > z.low and before > z.low:
            ext = float(b.low[i - k + 1 : i + 1].min())
            if ext <= z.low - sp.min_pierce_atr * atr:
                s = make_signal(
                    ctx, setup="failed_breakout", side=1, i=i, entry=float(b.high[i]) + tick,
                    stop=ext - sp.sl_buffer_atr * atr, valid_bars=sp.entry_valid_bars,
                    zone_id=z.id, extra={"zone_kind": z.kind},
                )
                if s:
                    out.append(s)
    out = out[:2]
    if sp.followed_max_bars > 0:
        out += _followed_reclaims(ctx, i, {(s.zone_id, s.side) for s in out})
    return out


def _followed_reclaims(ctx: Ctx, i: int, taken: set[tuple[str | None, int]]) -> list[Signal]:
    """Reclaim after 2..followed_max_bars consecutive outside closes, against the zone as
    it stood at the last close before the break (later merges cannot redraw it)."""
    sp = ctx.p.setups.failed_breakout
    b = ctx.bars
    atr = float(ctx.f.atr[i])
    close, open_ = b.close, b.open
    c = float(close[i])
    out: list[Signal] = []
    for start in range(max(1, i - sp.followed_max_bars), i - 1):
        before = start - 1
        hi, lo, cb = float(close[start:i].max()), float(close[start:i].min()), float(close[before])
        # Closes alone bound the level: it must sit between the outside closes and both inside ones.
        sides = [
            side for side in sp.sides
            if (hi < min(cb, c) if side == 1 else lo > max(cb, c))
            and any(side * (float(close[j]) - float(open_[j])) < 0 for j in range(start + 1, i))
        ]
        if not sides:
            continue
        for z in zones_at(b, ctx.f, before, ctx.p.zones):
            if z.born_idx > before:
                continue
            for side in sides:
                if (z.id, side) in taken:
                    continue
                level = float(z.low if side == 1 else z.high)
                if side * (cb - level) <= 0 or side * (c - level) <= 0:
                    continue
                if not all(side * (float(close[j]) - level) < 0 for j in range(start, i)):
                    continue
                follow = next(j for j in range(start + 1, i) if side * (float(close[j]) - float(open_[j])) < 0)
                ev = {"start_ts": int(b.ts[start]), "follow_ts": int(b.ts[follow]), "reclaim_ts": int(b.ts[i]),
                      "outside_closes": i - start, "level": level, "zone_low": float(z.low),
                      "zone_high": float(z.high), "zone_sources": list(z.sources), "zone_known_ts": int(b.ts[before])}
                ext = float(b.low[start : i + 1].min()) if side == 1 else float(b.high[start : i + 1].max())
                reason = "reclaim_body_wrong_direction" if side * (c - float(open_[i])) <= 0 else None
                if side * (level - ext) < sp.min_pierce_atr * atr:
                    reason = "insufficient_pierce"
                s = None
                if reason is None:
                    s = make_signal(
                        ctx, setup="failed_breakout", side=side, i=i,
                        entry=float(b.high[i]) + b.tick if side == 1 else float(b.low[i]) - b.tick,
                        stop=ext - side * sp.sl_buffer_atr * atr, valid_bars=sp.entry_valid_bars,
                        zone_id=z.id, extra={"zone_kind": z.kind, "fb_followed": ev},
                    )
                    if s is None:
                        reason = "geometry_rejected"
                if s is not None:
                    out.append(s)
                    taken.add((z.id, side))
                if ctx.ledger is not None:
                    ctx.ledger.append({"ts": int(b.ts[i]), "side": side, "zone_id": z.id,
                                       "reason": reason or "candidate", "signal_id": s.id if s else None, **ev})
    return out


def breakout_retest(ctx: Ctx, i: int) -> list[Signal]:
    """Strong close through a zone, pullback holds the zone, with-breakout signal bar."""
    sp = ctx.p.setups.breakout_retest
    f, b = ctx.f, ctx.bars
    atr = float(f.atr[i])
    tick = b.tick
    lo_i = max(1, i - sp.lookback)
    out: list[Signal] = []
    for z in ctx.zones(i):
        for side in sp.sides:
            if side == 1 and not f.bull_signal[i]:
                continue
            if side == -1 and not f.bear_signal[i]:
                continue
            brk = None
            for j in range(i - 1, lo_i - 1, -1):
                if z.born_idx >= j:
                    break
                body = side * (float(b.close[j]) - float(b.open[j]))
                level = z.high if side == 1 else z.low
                if (
                    body >= sp.breakout_body_atr * float(f.atr[j])
                    and side * (float(b.close[j]) - level) > 0
                    and side * (float(b.close[j - 1]) - level) <= 0
                ):
                    brk = j
                    break
            if brk is None:
                continue
            closes = b.close[brk : i + 1]
            if side == 1:
                if (closes < z.low).any() or float(b.low[i]) > z.high + sp.retest_atr * atr:
                    continue
                retest_low = float(b.low[brk + 1 : i + 1].min())
                s = make_signal(
                    ctx, setup="breakout_retest", side=1, i=i, entry=float(b.high[i]) + tick,
                    stop=min(retest_low, float(b.low[i])) - tick, valid_bars=sp.entry_valid_bars,
                    zone_id=z.id, extra={"zone_kind": z.kind, "breakout_idx": brk},
                )
            else:
                if (closes > z.high).any() or float(b.high[i]) < z.low - sp.retest_atr * atr:
                    continue
                retest_high = float(b.high[brk + 1 : i + 1].max())
                s = make_signal(
                    ctx, setup="breakout_retest", side=-1, i=i, entry=float(b.low[i]) - tick,
                    stop=max(retest_high, float(b.high[i])) + tick, valid_bars=sp.entry_valid_bars,
                    zone_id=z.id, extra={"zone_kind": z.kind, "breakout_idx": brk},
                )
            if s:
                out.append(s)
    return out[:2]


def squeeze_breakout(ctx: Ctx, i: int) -> list[Signal]:
    """Volatility contraction: tight L-bar box, enter on stop beyond its edge."""
    sp = ctx.p.setups.squeeze_breakout
    f, b = ctx.f, ctx.bars
    atr = float(f.atr[i])
    tick = b.tick
    L = sp.box_bars
    if i - L < 0 or not atr > 0:
        return []
    hi = float(b.high[i - L + 1 : i + 1].max())
    lo = float(b.low[i - L + 1 : i + 1].min())
    width = hi - lo
    if width <= 0 or width > sp.box_max_atr * atr:
        return []
    out: list[Signal] = []
    if 1 in sp.sides:
        s = make_signal(ctx, setup="squeeze_breakout", side=1, i=i, entry=hi + tick,
                        stop=lo - sp.sl_buffer_atr * atr, extra={"box_width_atr": round(width / atr, 3),
                        "target_box_mult": sp.target_box_mult})
        if s:
            s.tp1 = s.entry + sp.target_box_mult * width
            s.tp_remote = s.entry + sp.target_box_mult * width
            out.append(s)
    if -1 in sp.sides:
        s = make_signal(ctx, setup="squeeze_breakout", side=-1, i=i, entry=lo - tick,
                        stop=hi + sp.sl_buffer_atr * atr, extra={"box_width_atr": round(width / atr, 3),
                        "target_box_mult": sp.target_box_mult})
        if s:
            s.tp1 = s.entry - sp.target_box_mult * width
            s.tp_remote = s.entry - sp.target_box_mult * width
            out.append(s)
    return out[:2]


SETUPS: dict[str, Callable[[Ctx, int], list[Signal]]] = {
    "squeeze_breakout": squeeze_breakout,
    "trend_pullback": trend_pullback,
    "range_fade": range_fade,
    "failed_breakout": failed_breakout,
    "breakout_retest": breakout_retest,
}


def scan(ctx: Ctx, i: int) -> list[Signal]:
    regime = ctx.f.regime_name(i)
    ai = int(ctx.f.always_in[i])
    sw = getattr(ctx.p, "atr_setup_switch", None)
    allow: set[str] | None = None
    if sw is not None and sw.enabled:
        atr = float(ctx.f.atr[i])
        allowed = sw.low_vol_setups if atr < float(sw.atr_below) else sw.high_vol_setups
        allow = set(allowed) if allowed else None
    out: list[Signal] = []
    for name, fn in SETUPS.items():
        if allow is not None and name not in allow:
            continue
        sp = getattr(ctx.p.setups, name)
        if not sp.enabled or (sp.regimes and regime not in sp.regimes):
            continue
        for s in fn(ctx, i):
            if (sp.always_in == "with" and s.side != ai) or (sp.always_in == "not_against" and s.side == -ai):
                continue
            s.meta["regime"] = regime
            out.append(s)
    return out
