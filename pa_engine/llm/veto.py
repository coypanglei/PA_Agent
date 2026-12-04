"""Optional LLM veto at trigger time. Output is an enum, never a price.

Modes (params.llm.veto): off | cached (replay only, missing = allow) | live
(call on cache miss, write cache). Cache key = (signal_id, prompt_version, model),
so backtests that re-trigger the same signal reuse the stored verdict.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Callable

from pa_engine.config import ROOT
from pa_engine.core.types import Signal
from pa_engine.setups.base import Ctx

logger = logging.getLogger(__name__)

CACHE_PATH = ROOT / "data" / "llm_cache.sqlite"
REASONS = ("against_strong_trend", "climax_exhaustion", "inside_barbwire", "poor_signal_bar", "news_risk", "other")
PROMPT_DIR = Path(__file__).with_name("prompts")

Completion = Callable[[str, str], str]  # (system, user) -> raw text


class VetoCache:
    def __init__(self, path: Path = CACHE_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute(
            "create table if not exists veto (signal_id text, prompt text, model text, verdict text, reason text,"
            " raw text, ts integer, primary key (signal_id, prompt, model))"
        )

    def get(self, sid: str, prompt: str, model: str) -> tuple[str, str] | None:
        row = self.db.execute("select verdict, reason from veto where signal_id=? and prompt=? and model=?",
                              (sid, prompt, model)).fetchone()
        return (row[0], row[1]) if row else None

    def put(self, sid: str, prompt: str, model: str, verdict: str, reason: str, raw: str) -> None:
        self.db.execute("insert or replace into veto values (?,?,?,?,?,?,?)",
                        (sid, prompt, model, verdict, reason, raw, int(time.time())))
        self.db.commit()


def render_user_prompt(sig: Signal, ctx: Ctx, i: int, bars_shown: int = 40) -> str:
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
    text = raw.strip()
    start, end = text.find("{"), text.rfind("}")
    try:
        d = json.loads(text[start : end + 1])
    except (ValueError, json.JSONDecodeError):
        return "allow", "parse_error"
    verdict = str(d.get("verdict", "allow")).lower()
    reason = str(d.get("reason", "other")).lower()
    if verdict not in ("allow", "veto"):
        verdict = "allow"
    if reason not in REASONS:
        reason = "other"
    return verdict, reason


def openai_completion_from_env() -> tuple[Completion, str]:
    """PA_ENGINE_LLM_BASE_URL / PA_ENGINE_LLM_API_KEY / PA_ENGINE_LLM_MODEL."""
    from openai import OpenAI

    model = os.environ.get("PA_ENGINE_LLM_MODEL", "deepseek-chat")
    client = OpenAI(base_url=os.environ.get("PA_ENGINE_LLM_BASE_URL"), api_key=os.environ.get("PA_ENGINE_LLM_API_KEY"),
                    timeout=float(os.environ.get("PA_ENGINE_LLM_TIMEOUT", "20")))

    def complete(system: str, user: str) -> str:
        r = client.chat.completions.create(model=model, temperature=0,
                                           messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return r.choices[0].message.content or ""

    return complete, model


def make_veto_filter(mode: str, prompt_version: str, *, completion: Completion | None = None, model: str = "",
                     cache: VetoCache | None = None):
    """Engine SignalFilter: returns a veto reason or None."""
    if mode == "off":
        return None
    cache = cache or VetoCache()
    system = (PROMPT_DIR / f"veto_{prompt_version}.txt").read_text(encoding="utf-8")
    if mode == "live" and completion is None:
        completion, model = openai_completion_from_env()
    stats = {"hit": 0, "miss": 0, "called": 0, "error": 0}

    def flt(sig: Signal, ctx: Ctx, i: int) -> str | None:
        got = cache.get(sig.id, prompt_version, model)
        if got is None and mode == "live":
            try:
                raw = completion(system, render_user_prompt(sig, ctx, i))
                stats["called"] += 1
                verdict, reason = parse_verdict(raw)
                cache.put(sig.id, prompt_version, model, verdict, reason, raw)
                got = (verdict, reason)
            except Exception as exc:  # noqa: BLE001 - LLM failure must never block trading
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


def build_filters(params) -> list:
    """Signal filters implied by params.llm (empty when everything is off)."""
    flt = make_veto_filter(params.llm.veto, params.llm.prompt_version)
    return [flt] if flt is not None else []
