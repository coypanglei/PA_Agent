"""Synthetic-only feature benchmark. No historical files or MT5 connection.

Run from the project root with
    python reports/audit_20261217/feature_benchmark.py

Prints every repetition plus medians. Legacy and optimized calls alternate order
between repetitions after a warmup, with identical pre-generated inputs. Timing
covers output allocation, excludes data generation and equivalence assertions.
"""
from __future__ import annotations

import argparse
from dataclasses import fields
from importlib import import_module
import json
from pathlib import Path
import platform
import statistics
import sys
from time import perf_counter
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pa_engine.config import FeatureParams, RegimeParams
from pa_engine.core.types import BarFrame
from pa_engine.features.compute import Pivots

compute = import_module("pa_engine.features.compute")


def legacy_swing_levels(size: int, piv: Pivots):
    """Frozen pre-optimization implementation, used as a differential oracle."""
    last_sh = np.full(size, np.nan)
    prev_sh = np.full(size, np.nan)
    last_sl = np.full(size, np.nan)
    prev_sl = np.full(size, np.nan)
    cur = {True: [np.nan, np.nan], False: [np.nan, np.nan]}
    j = 0
    k = len(piv.idx)
    for i in range(size):
        while j < k and piv.conf[j] <= i:
            hi = bool(piv.is_high[j])
            cur[hi] = [float(piv.price[j]), cur[hi][0]]
            j += 1
        last_sh[i], prev_sh[i] = cur[True]
        last_sl[i], prev_sl[i] = cur[False]
    return last_sh, prev_sh, last_sl, prev_sl


def synthetic_bars(size: int, seed: int) -> BarFrame:
    rng = np.random.default_rng(seed)
    close = 2000. + np.cumsum(rng.normal(0., 1.5, size))
    open_ = np.concatenate(([2000.], close[:-1]))
    wick = np.abs(rng.normal(0., 1., (size, 2)))
    return BarFrame(
        ts=1_735_000_200_000 + np.arange(size, dtype=np.int64) * 900_000,
        open=open_, high=np.maximum(open_, close) + wick[:, 0],
        low=np.minimum(open_, close) - wick[:, 1], close=close,
        volume=np.ones(size), spread=np.full(size, .2), tf_ms=900_000, tick=.01,
    )


def assert_equivalent(a, b):
    for field in fields(a):
        x, y = getattr(a, field.name), getattr(b, field.name)
        if field.name == "pivots":
            for pf in fields(x):
                assert np.array_equal(getattr(x, pf.name), getattr(y, pf.name), equal_nan=True)
        elif isinstance(x, np.ndarray):
            assert x.dtype == y.dtype and np.array_equal(x, y, equal_nan=True), field.name
        else:
            assert x == y, field.name


def benchmark(size: int, repeats: int, seed: int, swing_n: int):
    bars = synthetic_bars(size, seed)
    fp, rp = FeatureParams(swing_n=swing_n), RegimeParams()
    piv = compute._pivots(bars.high, bars.low, swing_n)
    optimized = compute._swing_levels
    with patch.object(compute, "_swing_levels", legacy_swing_levels):
        old = compute.compute_features(bars, fp, rp)
    new = compute.compute_features(bars, fp, rp)
    assert_equivalent(old, new)
    del old, new
    timings = {name: [] for name in ("swing_old", "swing_new", "compute_old", "compute_new")}
    for repetition in range(repeats):
        order = [("old", legacy_swing_levels), ("new", optimized)]
        if repetition % 2:
            order.reverse()
        for name, fn in order:
            start = perf_counter()
            result = fn(size, piv)
            timings["swing_" + name].append(perf_counter() - start)
            del result
        for name, fn in order:
            with patch.object(compute, "_swing_levels", fn):
                start = perf_counter()
                result = compute.compute_features(bars, fp, rp)
                timings["compute_" + name].append(perf_counter() - start)
            del result
    medians = {name: statistics.median(values) for name, values in timings.items()}
    return {"size": size, "seed": seed, "swing_n": swing_n, "repeats": repeats,
            "pivot_count": len(piv.idx), "all_outputs_exact_equal_nan": True,
            "seconds": timings, "median_seconds": medians,
            "swing_speedup": medians["swing_old"] / medians["swing_new"],
            "compute_speedup": medians["compute_old"] / medians["compute_new"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[30000, 100000])
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--swing-n", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or args.swing_n < 1 or min(args.sizes) < 1:
        parser.error("sizes, repeats and swing-n must be positive")
    print(json.dumps({"python": platform.python_version(), "platform": platform.platform(),
                      "numpy": np.__version__, "pandas": pd.__version__,
                      "synthetic_only": True, "mt5_connected": False}))
    for size in args.sizes:
        print(json.dumps(benchmark(size, args.repeats, args.seed, args.swing_n)), flush=True)


if __name__ == "__main__":
    main()
