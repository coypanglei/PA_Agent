"""Offline audit benchmark. Does not initialize MT5 or write trading state."""
import json
import statistics
import sys
import time
import platform
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.engine.helpers import random_walk
from pa_engine.config import load_params
from pa_engine.features.compute import compute_features
from pa_engine.data.store import load_df, frame_from_df
from pa_engine.backtest.runner import run_backtest
from pa_engine.llm.bundle import build_llm
from pa_engine.llm.client import LlmCache
from pa_engine.engine.core import Engine, EventLog
from pa_engine.exec.sim_broker import SimBroker

p = load_params("v062")
out = {"python": platform.python_version(), "platform": platform.platform(), "params": p.version, "params_sha": p.sha(), "llm": p.llm.model_dump(), "timings": {}}
def measure(name, fn, n=5):
    times = []
    value = None
    for _ in range(n):
        t = time.perf_counter()
        value = fn()
        times.append((time.perf_counter() - t) * 1000)
    out["timings"][name] = {"runs":n,"median_ms":round(statistics.median(times),3),"min_ms":round(min(times),3),"max_ms":round(max(times),3)}
    return value

bars = random_walk(30000, seed=11)
f = measure("features_30000_synthetic", lambda: compute_features(bars, p.features, p.regime))
df = measure("read_entire_local_M15_parquet", lambda: load_df("XAUUSD", "M15"), n=3)
out["stored_M15_rows"] = len(df)
real = frame_from_df(df.tail(30000).reset_index(drop=True), "M15")
f = measure("features_30000_real", lambda: compute_features(real, p.features, p.regime))
cache = LlmCache(Path(":memory:"))
llm = build_llm(p, cache=cache)
broker = SimBroker(p, real, f)
engine = Engine(p, broker, filters=llm.filters, tp1_hook=llm.tp1_hook, log=EventLog(keep=False))
# Repeated evaluation of the last historical bar measures local processing only.
measure("on_bar_close_30000_real", lambda: engine.on_bar_close(real, f, len(real)-1), n=5)
small = random_walk(3000, seed=11)
r = measure("backtest_3000_synthetic_unfiltered", lambda: run_backtest(p, small, start_ms=int(small.ts[0]), end_ms=int(small.ts[-1])+small.tf_ms), n=3)
out["backtest_placed"] = r.placed
# Every array is checked at multiple prefixes, including vol_rank omitted by the existing test.
import numpy as np
full = compute_features(small, p.features, p.regime)
violations = []
for k in (300, 777, 1500, 2999):
    part = compute_features(small.slice(0,k), p.features, p.regime)
    for name, value in vars(full).items():
        if isinstance(value,np.ndarray) and len(value)==len(small):
            if not np.allclose(getattr(part,name)[-1],value[k-1],equal_nan=True):
                violations.append({"feature":name,"prefix":k})
out["sampled_prefix_causality_violations"] = violations
print(json.dumps(out, ensure_ascii=True, indent=2))
cache.db.close()
