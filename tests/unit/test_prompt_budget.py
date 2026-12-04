"""Unit tests for Stage 2 prefix-chain context budgeting."""
from __future__ import annotations

from pa_agent.ai.prompt_budget import (
    CONTEXT_BUDGET_CHECK_DISABLED_PCT,
    stage2_prefix_chain_within_budget,
)


def test_budget_check_disabled_when_warn_pct_high():
    msgs = [{"role": "user", "content": "x" * 1_000_000}]
    assert stage2_prefix_chain_within_budget(
        stage1_messages=msgs,
        stage2_user_content="y" * 500_000,
        context_window=128_000,
        warn_pct=CONTEXT_BUDGET_CHECK_DISABLED_PCT,
    )


def test_budget_rejects_huge_chain_when_warn_pct_low():
    msgs = [{"role": "user", "content": "x" * 400_000}]
    assert not stage2_prefix_chain_within_budget(
        stage1_messages=msgs,
        stage2_user_content="y" * 200_000,
        context_window=128_000,
        warn_pct=80.0,
        completion_reserve_tokens=8_000,
    )