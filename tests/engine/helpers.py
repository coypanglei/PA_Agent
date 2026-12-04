from __future__ import annotations

import numpy as np

from pa_engine.core.types import BarFrame

T0 = 1_735_000_000_000 - (1_735_000_000_000 % 900_000)


def frame(ohlc: list[tuple[float, float, float, float]], *, spread: float = 0.0, tf_ms: int = 900_000, t0: int = T0) -> BarFrame:
    a = np.asarray(ohlc, dtype=float)
    n = len(a)
    return BarFrame(
        ts=t0 + np.arange(n, dtype=np.int64) * tf_ms,
        open=a[:, 0], high=a[:, 1], low=a[:, 2], close=a[:, 3],
        volume=np.ones(n), spread=np.full(n, spread), tf_ms=tf_ms, tick=0.01,
    )


def random_walk(n: int = 1500, seed: int = 1, start: float = 2000.0) -> BarFrame:
    rng = np.random.default_rng(seed)
    close = start + np.cumsum(rng.normal(0, 1.5, n) + 0.3 * np.sin(np.arange(n) / 40))
    open_ = np.concatenate(([start], close[:-1]))
    wig = np.abs(rng.normal(0, 1.0, (n, 2)))
    high = np.maximum(open_, close) + wig[:, 0]
    low = np.minimum(open_, close) - wig[:, 1]
    return frame(list(zip(open_, high, low, close)), spread=0.2)
