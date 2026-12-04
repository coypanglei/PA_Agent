"""Heuristic prompt token budgeting for prefix-chain vs standalone Stage 2."""
from __future__ import annotations

from collections.abc import Iterable

# warn_pct >= this value disables per-request budget checks (settings default).
CONTEXT_BUDGET_CHECK_DISABLED_PCT = 100.0

# Reserve completion + thinking headroom before declaring context full.
_DEFAULT_COMPLETION_RESERVE = 48_000


def estimate_messages_prompt_tokens(messages: Iterable[dict]) -> int:
    """Rough token count from message contents (mixed zh/JSON)."""
    chars = 0
    n = 0
    for m in messages:
        n += 1
        chars += len(str(m.get("content") or ""))
    # ~2.2 chars/token for PA prompts; small per-message overhead.
    return max(1, int(chars / 2.2) + 32 * n)


def stage2_prefix_chain_within_budget(
    *,
    stage1_messages: list[dict],
    stage2_user_content: str,
    context_window: int,
    warn_pct: float,
    completion_reserve_tokens: int = _DEFAULT_COMPLETION_RESERVE,
) -> bool:
    """True if Stage 2 may reuse Stage 1 messages in the same API conversation."""
    if warn_pct >= CONTEXT_BUDGET_CHECK_DISABLED_PCT:
        return True
    window = max(1, int(context_window or 1))
    limit = int(window * (float(warn_pct) / 100.0)) - int(completion_reserve_tokens)
    if limit <= 0:
        return False
    chain = [*stage1_messages, {"role": "user", "content": stage2_user_content}]
    return estimate_messages_prompt_tokens(chain) <= limit


def stage1_delta_chain_within_budget(
    *,
    prior_messages: list[dict],
    continuation_user_content: str,
    context_window: int,
    warn_pct: float,
    updated_assistant_content: str | None = None,
    completion_reserve_tokens: int = _DEFAULT_COMPLETION_RESERVE,
) -> bool:
    """True if Stage 1 delta may append a slim turn on the prior API conversation."""
    msgs = [dict(m) for m in prior_messages]
    if not msgs:
        return False
    if updated_assistant_content is not None:
        if msgs[-1].get("role") == "assistant":
            msgs[-1] = {"role": "assistant", "content": updated_assistant_content}
        else:
            msgs.append({"role": "assistant", "content": updated_assistant_content})
    msgs.append({"role": "user", "content": continuation_user_content})
    return stage2_prefix_chain_within_budget(
        stage1_messages=msgs[:-1],
        stage2_user_content=continuation_user_content,
        context_window=context_window,
        warn_pct=warn_pct,
        completion_reserve_tokens=completion_reserve_tokens,
    )