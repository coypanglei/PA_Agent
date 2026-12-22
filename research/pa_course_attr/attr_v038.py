"""Attribute the saved v038 baseline trades to three course rules. Read-only on params and engine.

Rules, all measured on closed bars up to the signal bar:
  1. range thirds: where the signal close sits inside the 20-bar and 60-bar high-low range.
     Course: fade longs in the lower third, shorts in the upper third, skip the middle.
  2. failed-breakout episode: consecutive closes outside the signal zone before the reclaim,
     and whether any of them (after the first) had a body in the breakout direction.
  3. boundary scale: whether the zone edge sits at the extreme of the larger 60-bar range,
     or is an inner boundary that the larger range still contains.

    python research/pa_course_attr/attr_v038.py reports/backtest/<run_id> [v062]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pa_engine.config import load_params  # noqa: E402
from pa_engine.data.store import load_frame  # noqa: E402
from pa_engine.features.compute import compute_features  # noqa: E402
from pa_engine.zones.build import zones_at  # noqa: E402

EDGE_ATR = 0.5  # zone edge within this many ATR of the larger-range extreme counts as "at the extreme"


def third(pos: float, side: int) -> str:
    """Bucket by where the trade's own edge is: 'edge' is the third the course fades from."""
    if not np.isfinite(pos):
        return "unknown"
    own = pos if side == -1 else 1.0 - pos  # 1.0 = at the edge this side fades
    if own >= 2 / 3:
        return "edge_third"
    if own >= 1 / 3:
        return "middle_third"
    return "wrong_third"


def range_pos(bars, i: int, n: int, price: float | None = None) -> float:
    lo_i = max(0, i - n + 1)
    hi, lo = float(bars.high[lo_i : i + 1].max()), float(bars.low[lo_i : i + 1].min())
    px = float(bars.close[i]) if price is None else price
    return (px - lo) / (hi - lo) if hi > lo else float("nan")


def episode(bars, zone, side: int, i: int) -> dict:
    level = float(zone.high if side == -1 else zone.low)
    # A short fades an upside break, so outside means close above zone.high; long is the mirror.
    j = i - 1
    while j >= 0 and i - j <= 8 and side * (float(bars.close[j]) - level) < 0:
        j -= 1
    start = j + 1
    outside = i - start
    if outside == 0:
        return {"episode": "wick_only", "outside_closes": 0}
    follow = any(side * (float(bars.close[k]) - float(bars.open[k])) < 0 for k in range(start + 1, i))
    kind = "single_close" if outside == 1 else ("followed" if follow else "multi_close_no_follow")
    return {"episode": kind, "outside_closes": outside, "left_censored": outside >= 8}


def boundary(bars, zone, side: int, i: int, atr: float) -> str:
    lo_i = max(0, i - 59)
    edge = float(zone.high if side == -1 else zone.low)
    extreme = float(bars.high[lo_i : i + 1].max()) if side == -1 else float(bars.low[lo_i : i + 1].min())
    return "at_large_extreme" if abs(extreme - edge) <= EDGE_ATR * atr else "inner_boundary"


def stats(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"n": 0}
    r = df["r"]
    return {"n": int(len(df)), "sum_r": round(float(r.sum()), 2), "avg_r": round(float(r.mean()), 3),
            "win": round(float((r > 0).mean()), 3)}


def grouped(df: pd.DataFrame, key: str) -> dict:
    out = {k: stats(g) for k, g in df.groupby(key)}
    for label, mask in (("early<2018", df.entry_ts < 1514764800000), ("late>=2018", df.entry_ts >= 1514764800000)):
        out[label] = {k: stats(g) for k, g in df[mask].groupby(key)}
    return out


def main() -> None:
    run = Path(sys.argv[1])
    version = sys.argv[2] if len(sys.argv) > 2 else "v038"
    trades = pd.read_parquet(run / "trades.parquet")
    base = trades[trades.reentry_n == 0].copy()
    p = load_params(version)
    bars = load_frame(p.symbol, p.timeframe)
    f = compute_features(bars, p.features, p.regime)
    idx = {int(ts) + bars.tf_ms: k for k, ts in enumerate(bars.ts)}

    rows = []
    for t in base.itertuples(index=False):
        i = idx.get(int(t.signal_ts))
        if i is None:
            continue
        side = int(t.side)
        extreme = float(bars.high[i]) if side == -1 else float(bars.low[i])
        row = {"trade_id": t.trade_id, "setup": t.setup, "side": side, "entry_ts": int(t.entry_ts), "r": float(t.r),
               "third20": third(range_pos(bars, i, 20), side), "third60": third(range_pos(bars, i, 60), side),
               "touch20": third(range_pos(bars, i, 20, extreme), side),
               "touch60": third(range_pos(bars, i, 60, extreme), side)}
        zone = next((z for z in zones_at(bars, f, i, p.zones) if z.id == t.zone_id), None) if t.zone_id else None
        if zone is not None:
            row["boundary"] = boundary(bars, zone, side, i, float(f.atr[i]))
            if t.setup == "failed_breakout":
                row.update(episode(bars, zone, side, i))
        else:
            row["boundary"] = "zone_missing"
            if t.setup == "failed_breakout":
                row["episode"] = "zone_missing"
        rows.append(row)

    df = pd.DataFrame(rows)
    fb = df[df.setup == "failed_breakout"]
    report = {
        "run": run.name, "params": version, "trades": int(len(trades)), "primary_trades": int(len(df)),
        "reentries_excluded": int((trades.reentry_n > 0).sum()),
        "all": stats(df),
        "by_setup": {k: stats(g) for k, g in df.groupby("setup")},
        "third20": grouped(df, "third20"), "third60": grouped(df, "third60"),
        "touch20": grouped(df, "touch20"), "touch60": grouped(df, "touch60"),
        "touch20_by_setup": {s: grouped(g, "touch20") for s, g in df.groupby("setup")},
        "third20_by_setup": {s: grouped(g, "third20") for s, g in df.groupby("setup")},
        "boundary": grouped(df, "boundary"),
        "boundary_by_setup": {s: grouped(g, "boundary") for s, g in df.groupby("setup")},
        "fb_episode": grouped(fb, "episode"),
        "fb_outside_closes": grouped(fb.assign(bucket=fb.outside_closes.clip(upper=3).astype(int).astype(str)), "bucket"),
    }
    out = Path(__file__).with_name(f"attr_{version}.json")
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    df.to_csv(Path(__file__).with_name(f"attr_{version}_trades.csv"), index=False)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
