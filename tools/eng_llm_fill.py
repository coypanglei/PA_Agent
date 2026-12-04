"""Fill LLM caches for a params version / period (resumable via sqlite).

Environment (required for live calls):
  PA_ENGINE_LLM_BASE_URL  PA_ENGINE_LLM_API_KEY  PA_ENGINE_LLM_MODEL

Example:
  python tools/eng_llm_fill.py --params v004 --period train --veto --context --tp1
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_engine.backtest.api import DataSet  # noqa: E402
from pa_engine.backtest.registry import period_bounds  # noqa: E402
from pa_engine.backtest.runner import run_backtest  # noqa: E402
from pa_engine.config import apply_cli_overrides, load_params  # noqa: E402
from pa_engine.llm.bundle import build_llm  # noqa: E402
from pa_engine.llm.client import LlmCache, openai_completion_from_env  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v004")
    ap.add_argument("--period", default="train")
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--veto", action="store_true")
    ap.add_argument("--context", action="store_true")
    ap.add_argument("--tp1", action="store_true")
    ap.add_argument("--no-m1", action="store_true")
    ap.add_argument("--prompt", default=None, help="override llm.prompt_version, e.g. v2")
    args = ap.parse_args()
    if not (args.veto or args.context or args.tp1):
        ap.error("enable at least one of --veto --context --tp1")
    for k in ("PA_ENGINE_LLM_BASE_URL", "PA_ENGINE_LLM_API_KEY"):
        if not os.environ.get(k):
            print(f"missing env {k}", file=sys.stderr)
            return 2

    completion, model = openai_completion_from_env()
    print(f"model={model}", flush=True)
    cache = LlmCache()
    n_calls = {"n": 0, "t0": time.perf_counter()}

    def tracked(system: str, user: str) -> str:
        n_calls["n"] += 1
        t = time.perf_counter()
        raw = completion(system, user)
        dt = time.perf_counter() - t
        if n_calls["n"] == 1 or n_calls["n"] % 10 == 0:
            avg = (time.perf_counter() - n_calls["t0"]) / n_calls["n"]
            print(f"  call {n_calls['n']}: {dt:.1f}s (avg {avg:.1f}s) cache={cache.counts()}", flush=True)
        return raw

    p = apply_cli_overrides(load_params(args.params), args.set)
    use = list(p.llm.use) or (["day_type"] if args.context else [])
    llm_upd = {
        "veto": "live" if args.veto else "off",
        "context": "live" if args.context else "off",
        "tp1": "live" if args.tp1 else "off",
        "use": use,
    }
    if args.prompt:
        llm_upd["prompt_version"] = args.prompt
    p = p.model_copy(update={"llm": p.llm.model_copy(update=llm_upd)})
    before = cache.counts()
    print(f"cache before: {before}", flush=True)
    bundle = build_llm(p, completion=tracked, model=model, cache=cache)
    print("loading bars…", flush=True)
    ds = DataSet.load(p.symbol, use_m1=not args.no_m1)
    a, b = period_bounds(args.period)
    print(f"running {args.period}…", flush=True)
    t0 = time.perf_counter()
    res = run_backtest(p, ds.bars, start_ms=a, end_ms=b, m1=ds.m1, features=ds.features(p),
                       filters=bundle.filters, tp1_hook=bundle.tp1_hook)
    after = cache.counts()
    print(f"cache after:  {after}", flush=True)
    print(f"stats: {bundle.stats}", flush=True)
    print(f"trades={len(res.trades)} vetoed={dict(res.vetoed)} placed={res.placed} "
          f"llm_calls={n_calls['n']} seconds={time.perf_counter() - t0:.1f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
