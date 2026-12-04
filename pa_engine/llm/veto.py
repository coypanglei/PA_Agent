"""Optional LLM veto at trigger time. Output is an enum, never a price.

Modes (params.llm.veto): off | cached (replay only, missing = allow) | live
(call on cache miss, write cache). Cache key = (signal_id, prompt_version, model).
"""
from __future__ import annotations

import logging

from pa_engine.core.types import Signal
from pa_engine.llm.client import Completion, LlmCache, extract_json, load_prompt, openai_completion_from_env
from pa_engine.setups.base import Ctx

logger = logging.getLogger(__name__)

REASONS = ("against_strong_trend", "climax_exhaustion", "inside_barbwire", "poor_signal_bar", "news_risk", "other")

# Back-compat for tests and older imports
from pa_engine.llm.client import CACHE_PATH as CACHE_PATH  # noqa: F401

VetoCache = LlmCache


def render_user_prompt(sig: Signal, ctx: Ctx, i: int, bars_shown: int = 24) -> str:
    b, f = ctx.bars, ctx.f
    lo = max(0, i - bars_shown + 1)
    rows = [
        f"{k - i:+d},{b.open[k]:.2f},{b.high[k]:.2f},{b.low[k]:.2f},{b.close[k]:.2f},{f.ema[k]:.2f}"
        for k in range(lo, i + 1)
    ]
    return "\n".join([
        f"setup={sig.setup} side={'long' if sig.side == 1 else 'short'} entry={sig.entry:.2f} stop={sig.stop:.2f}",
        f"program_regime={f.regime_name(i)} always_in={int(f.always_in[i])} atr={f.atr[i]:.2f}",
        "bars (offset,open,high,low,close,ema20), last row = signal bar:",
        *rows,
    ])


def parse_verdict(raw: str) -> tuple[str, str]:
    try:
        d = extract_json(raw)
    except (ValueError, Exception):
        return "allow", "parse_error"
    verdict = str(d.get("verdict", "allow")).lower()
    reason = str(d.get("reason", "other")).lower()
    if verdict not in ("allow", "veto"):
        verdict = "allow"
    if reason not in REASONS:
        reason = "other"
    return verdict, reason


def make_veto_filter(mode: str, prompt_version: str, *, completion: Completion | None = None, model: str = "",
                     cache: LlmCache | None = None):
    """Engine SignalFilter: returns a veto reason or None."""
    if mode == "off":
        return None
    cache = cache or LlmCache()
    system = load_prompt(f"veto_{prompt_version}.txt")
    if mode == "live" and completion is None:
        completion, model = openai_completion_from_env()
    stats = {"hit": 0, "miss": 0, "called": 0, "error": 0}

    def flt(sig: Signal, ctx: Ctx, i: int) -> str | None:
        got = cache.get_veto(sig.id, prompt_version, model)
        if got is None and mode == "live":
            try:
                raw = completion(system, render_user_prompt(sig, ctx, i))
                stats["called"] += 1
                verdict, reason = parse_verdict(raw)
                if reason == "parse_error":
                    stats["error"] += 1
                    logger.warning("llm veto parse_error, allowing once: %s", raw[:120])
                    return None
                cache.put_veto(sig.id, prompt_version, model, verdict, reason, raw)
                got = (verdict, reason)
            except Exception as exc:  # noqa: BLE001
                stats["error"] += 1
                logger.warning("llm veto failed, allowing: %s", exc)
                return None
        if got is None:
            stats["miss"] += 1
            return None
        stats["hit"] += 1
        return f"llm:{got[1]}" if got[0] == "veto" else None

    flt.stats = stats  # type: ignore[attr-defined]
    return flt
