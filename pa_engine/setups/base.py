"""Shared setup context and signal construction (stop floors, R targets, expiry)."""
from __future__ import annotations

from dataclasses import dataclass, field

from pa_engine.config import Params
from pa_engine.core.ids import stable_id
from pa_engine.core.types import BarFrame, Signal, Zone
from pa_engine.features.compute import Features, snapshot
from pa_engine.zones.build import zones_at


@dataclass
class Ctx:
    bars: BarFrame
    f: Features
    p: Params
    _zones: dict[int, list[Zone]] = field(default_factory=dict)
    ledger: list[dict] | None = None

    def zones(self, i: int) -> list[Zone]:
        z = self._zones.get(i)
        if z is None:
            z = zones_at(self.bars, self.f, i, self.p.zones)
            self._zones = {i: z}
        return z

    def bar_close_ts(self, i: int) -> int:
        return int(self.bars.ts[i]) + self.bars.tf_ms


def make_signal(
    ctx: Ctx,
    *,
    setup: str,
    side: int,
    i: int,
    entry: float,
    stop: float,
    entry_type: str = "stop",
    valid_bars: int | None = None,
    zone_id: str | None = None,
    extra: dict | None = None,
) -> Signal | None:
    sp = ctx.p.setups
    ex = ctx.p.exits
    atr = float(ctx.f.atr[i])
    if not atr > 0:
        return None
    tick = ctx.bars.tick
    entry = round(round(entry / tick) * tick, 10)
    floor = sp.min_stop_atr * atr
    if side * (entry - stop) < floor:
        if sp.min_stop_action == "skip":
            return None
        stop = entry - side * floor
    risk = side * (entry - stop)
    if risk <= 0 or risk > sp.max_stop_atr * atr:
        return None
    stop = round(round(stop / tick) * tick, 10)
    risk = side * (entry - stop)
    meta = {"features": snapshot(ctx.f, i)}
    if extra:
        meta.update(extra)
    return Signal(
        id=stable_id(setup, side, int(ctx.bars.ts[i]), zone_id),
        setup=setup,
        side=side,
        entry_type=entry_type,
        entry=entry,
        stop=stop,
        tp1=entry + side * ex.tp1_r * risk,
        tp_remote=entry + side * ex.tp_remote_r * risk,
        ts=ctx.bar_close_ts(i),
        expires_ts=ctx.bar_close_ts(i) + (valid_bars or sp.entry_valid_bars) * ctx.bars.tf_ms,
        zone_id=zone_id,
        meta=meta,
    )
