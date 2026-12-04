from pathlib import Path

import pa_agent.mt5_bridge.plans_store as store
from pa_agent.mt5_bridge.plans_store import OpenTradePlan, list_plans, prune_stale_plans


def _plan(plan_id: str) -> OpenTradePlan:
    return OpenTradePlan(
        plan_id=plan_id,
        symbol="XAUUSD",
        is_buy=False,
        entry=3600.0,
        stop=3610.0,
        tp1=3580.0,
        tp2=3570.0,
        magic=42,
        ticket_a=1001,
        plan_mode="single_tp1_trail",
        created_at="2026-12-01T01:00:00+00:00",
    )


def test_prune_stale_plans_keeps_only_latest(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(store, "MT5_OPEN_PLANS_DIR", tmp_path)
    store.save_plan(_plan("old-a"))
    store.save_plan(_plan("old-b"))
    store.save_plan(_plan("keep-me"))

    removed = prune_stale_plans(symbol="XAUUSD", magic=42, keep_plan_id="keep-me")

    assert set(removed) == {"old-a", "old-b"}
    ids = {p.plan_id for p in list_plans()}
    assert ids == {"keep-me"}