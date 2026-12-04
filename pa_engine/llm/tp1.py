"""Optional one-shot LLM decision at TP1: hold (breakeven) or tighten (+0.5R lock)."""
from __future__ import annotations

import logging
from typing import Callable

from pa_engine.config import ExitParams
from pa_engine.core.types import Position
from pa_engine.exec.rules import breakeven_sl
from pa_engine.llm.client import Completion, LlmCache, extract_json, load_prompt, openai_completion_from_env

logger = logging.getLogger(__name__)

ACTIONS = ("hold", "tighten")
REASONS = ("trend_continues", "climax_at_tp1", "into_resistance", "second_leg_unlikely", "other")
TIGHTEN_OFFSET_R = 0.5


def render_tp1_prompt(pos: Position) -> str:
    sig = pos.signal
    f = (sig.meta or {}).get("features") or {}
    return "\n".join([
        f"setup={sig.setup} side={'long' if pos.side == 1 else 'short'}",
        f"fill={pos.fill_price:.2f} tp1={sig.tp1:.2f} tp_remote={sig.tp_remote:.2f} init_sl={pos.init_sl:.2f}",
        f"best={pos.best:.2f} worst={pos.worst:.2f} mfe_r={(pos.side * (pos.best - pos.fill_price) / max(pos.init_risk, 1e-12)):.2f}",
        f"program_regime={sig.meta.get('regime', '')} atr={float(f.get('atr') or 0):.2f}",
        f"always_in={f.get('always_in')} body_ratio={f.get('body_ratio')} close_pos={f.get('close_pos')}",
    ])


def parse_tp1(raw: str) -> tuple[str, str]:
    try:
        d = extract_json(raw)
    except Exception:
        return "hold", "parse_error"
    action = str(d.get("action", "hold")).lower()
    reason = str(d.get("reason", "other")).lower()
    if action not in ACTIONS:
        action = "hold"
    if reason not in REASONS:
        reason = "other"
    return action, reason


def make_tp1_decide(mode: str, prompt_version: str, exits: ExitParams, *,
                    completion: Completion | None = None, model: str = "",
                    cache: LlmCache | None = None) -> Callable[[Position], float | None] | None:
    """Returns an Engine.on_tp1 hook, or None when off."""
    if mode == "off":
        return None
    cache = cache or LlmCache()
    system = load_prompt(f"tp1_{prompt_version}.txt")
    if mode == "live" and completion is None:
        completion, model = openai_completion_from_env()
    stats = {"hit": 0, "miss": 0, "called": 0, "error": 0, "tighten": 0, "hold": 0}

    def hook(pos: Position) -> float | None:
        key = pos.signal.id
        got = cache.get_tp1(key, prompt_version, model)
        if got is None and mode == "live":
            try:
                raw = completion(system, render_tp1_prompt(pos))
                stats["called"] += 1
                action, reason = parse_tp1(raw)
                if reason == "parse_error":
                    stats["error"] += 1
                    logger.warning("llm tp1 parse_error, holding: %s", raw[:120])
                    return breakeven_sl(pos, exits)
                cache.put_tp1(key, prompt_version, model, action, reason, raw)
                got = (action, reason)
            except Exception as exc:  # noqa: BLE001
                stats["error"] += 1
                logger.warning("llm tp1 failed, holding: %s", exc)
                return breakeven_sl(pos, exits)
        if got is None:
            stats["miss"] += 1
            return breakeven_sl(pos, exits)
        stats["hit"] += 1
        if got[0] == "tighten":
            stats["tighten"] += 1
            tight = exits.model_copy(update={"be_after_tp1": True, "be_offset_r": TIGHTEN_OFFSET_R})
            return breakeven_sl(pos, tight)
        stats["hold"] += 1
        return breakeven_sl(pos, exits)

    hook.stats = stats  # type: ignore[attr-defined]
    return hook
