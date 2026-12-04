"""Support/resistance zones known at bar i (confirmed swings + previous broker day)."""
from __future__ import annotations

import numpy as np

from pa_engine.config import ZoneParams
from pa_engine.core.ids import stable_id
from pa_engine.core.types import BarFrame, Zone
from pa_engine.features.compute import Features

_PRIORITY = {"prev_day_high": 0, "prev_day_low": 0, "swing_high": 1, "swing_low": 1}


def _raw_zones(bars: BarFrame, f: Features, i: int, zp: ZoneParams) -> list[Zone]:
    min_w = zp.min_width_atr * float(f.atr[i])
    out: list[Zone] = []
    if zp.use_swings:
        piv = f.pivots
        hi = int(np.searchsorted(piv.conf, i, side="right"))
        lo = int(np.searchsorted(piv.idx, i - zp.swing_lookback, side="left"))
        for k in range(lo, hi):
            j = int(piv.idx[k])
            born = int(piv.conf[k])
            if piv.is_high[k]:
                top = float(bars.high[j])
                bottom = min(max(float(bars.open[j]), float(bars.close[j])), top - min_w)
                kind = "swing_high"
            else:
                bottom = float(bars.low[j])
                top = max(min(float(bars.open[j]), float(bars.close[j])), bottom + min_w)
                kind = "swing_low"
            sid = stable_id(kind, int(bars.ts[j]))
            out.append(Zone(id=sid, kind=kind, low=bottom, high=top, born_idx=born, sources=(sid,)))
    if zp.use_prev_day and np.isfinite(f.prev_day_high[i]):
        born = int(f.day_start[i])
        day_ts = int(bars.ts[born])
        pdh, pdl = float(f.prev_day_high[i]), float(f.prev_day_low[i])
        a = stable_id("prev_day_high", day_ts)
        b = stable_id("prev_day_low", day_ts)
        out.append(Zone(id=a, kind="prev_day_high", low=pdh - min_w, high=pdh, born_idx=born, sources=(a,)))
        out.append(Zone(id=b, kind="prev_day_low", low=pdl, high=pdl + min_w, born_idx=born, sources=(b,)))
    return out


def _merge(zones: list[Zone], gap: float) -> list[Zone]:
    if not zones:
        return []
    zones = sorted(zones, key=lambda z: z.low)
    merged: list[Zone] = []
    cur = zones[0]
    for z in zones[1:]:
        if z.low <= cur.high + gap:
            kind = cur.kind if _PRIORITY[cur.kind] <= _PRIORITY[z.kind] else z.kind
            sources = tuple(sorted(set(cur.sources) | set(z.sources)))
            cur = Zone(
                id=stable_id(*sources),
                kind=kind,
                low=min(cur.low, z.low),
                high=max(cur.high, z.high),
                born_idx=min(cur.born_idx, z.born_idx),
                sources=sources,
            )
        else:
            merged.append(cur)
            cur = z
    merged.append(cur)
    return merged


def zones_at(bars: BarFrame, f: Features, i: int, zp: ZoneParams) -> list[Zone]:
    zones = _merge(_raw_zones(bars, f, i, zp), zp.merge_atr * float(f.atr[i]))
    price = float(bars.close[i])
    above = sorted((z for z in zones if z.mid >= price), key=lambda z: z.low - price)
    below = sorted((z for z in zones if z.mid < price), key=lambda z: price - z.high)
    return above[: zp.max_per_side] + below[: zp.max_per_side]
