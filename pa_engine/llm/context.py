"""Optional day-type context: once per local day, LLM says trend/range/mixed.

Used as a signal filter: on trend days, range_fade and failed_breakout are vetoed
(unless bias matches the trade side and params.llm.use includes \"bias\").
"""
from __future__ import annotations

import logging

from pa_engine.core.types import Signal
from pa_engine.llm.client import Completion, LlmCache, extract_json, load_prompt, openai_completion_from_env
from pa_engine.setups.base import Ctx

logger = logging.getLogger(__name__)

DAY_TYPES = ("trend", "range", "mixed")
BIASES = ("long", "short", "both", "none")
RANGE_SETUPS = frozenset({"range_fade", "failed_breakout"})


def render_day_prompt(ctx: Ctx, i: int, bars_shown: int = 32) -> str:
    b, f = ctx.bars, ctx.f
    lo = max(0, i - bars_shown + 1)
    rows = [
        f"{k - i:+d},{b.open[k]:.2f},{b.high[k]:.2f},{b.low[k]:.2f},{b.close[k]:.2f},"
        f"{f.regime_name(k)},{int(f.always_in[k])}"
        for k in range(lo, i + 1)
    ]
    return "\n".join([
        f"symbol={ctx.p.symbol} tf={ctx.p.timeframe} program_regime_now={f.regime_name(i)} always_in={int(f.always_in[i])}",
        "bars (offset,open,high,low,close,program_regime,always_in), last row = latest closed bar:",
        *rows,
    ])


def parse_context(raw: str) -> tuple[str, str]:
    try:
        d = extract_json(raw)
    except Exception:
        return "mixed", "both"
    day_type = str(d.get("day_type", "mixed")).lower()
    bias = str(d.get("bias", "both")).lower()
    if day_type not in DAY_TYPES:
        day_type = "mixed"
    if bias not in BIASES:
        bias = "both"
    return day_type, bias


def day_key(symbol: str, local_day: int) -> str:
    return f"{symbol}:{local_day}"


def make_context_filter(mode: str, prompt_version: str, use: list[str], *,
                        completion: Completion | None = None, model: str = "",
                        cache: LlmCache | None = None, tz_hours: float = 8.0):
    """Filter that refreshes the day context then optionally blocks range setups on trend days."""
    if mode == "off" or "day_type" not in use:
        return None
    cache = cache or LlmCache()
    system = load_prompt(f"context_{prompt_version}.txt")
    if mode == "live" and completion is None:
        completion, model = openai_completion_from_env()
    stats = {"hit": 0, "miss": 0, "called": 0, "error": 0}
    use_bias = "bias" in use
    tz_ms = int(tz_hours * 3_600_000)

    def _local_day(ts_ms: int) -> int:
        return int((ts_ms + tz_ms) // 86_400_000)

    def _resolve(ctx: Ctx, i: int) -> tuple[str, str] | None:
        key = day_key(ctx.p.symbol, _local_day(int(ctx.bars.ts[i]) + ctx.bars.tf_ms))
        got = cache.get_context(key, prompt_version, model)
        if got is None and mode == "live":
            try:
                raw = completion(system, render_day_prompt(ctx, i))
                stats["called"] += 1
                if not raw.strip().startswith("{"):
                    stats["error"] += 1
                    logger.warning("llm context parse_error, skipping filter: %s", raw[:120])
                    return None
                day_type, bias = parse_context(raw)
                cache.put_context(key, prompt_version, model, day_type, bias, raw)
                got = (day_type, bias)
            except Exception as exc:  # noqa: BLE001
                stats["error"] += 1
                logger.warning("llm context failed, allowing: %s", exc)
                return None
        if got is None:
            stats["miss"] += 1
            return None
        stats["hit"] += 1
        return got

    def flt(sig: Signal, ctx: Ctx, i: int) -> str | None:
        got = _resolve(ctx, i)
        if got is None or sig.setup not in RANGE_SETUPS:
            return None
        day_type, bias = got
        if day_type != "trend":
            return None
        if use_bias:
            if bias == "both":
                return "llm:day_trend"
            if bias == "long" and sig.side == 1:
                return None
            if bias == "short" and sig.side == -1:
                return None
            if bias in ("long", "short"):
                return "llm:day_trend_against"
            return "llm:day_trend"
        return "llm:day_trend"

    flt.stats = stats  # type: ignore[attr-defined]
    return flt
