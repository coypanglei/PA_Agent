from __future__ import annotations

from pa_agent.data.base import KlineBar
from pa_agent.shadow.sim_refresh import _bars_from_kline_dicts, refresh_record_shadow_sim

TF_MS = 15 * 60 * 1000
K1 = 1_700_000_000_000


def bar(i: int, *, high: float, low: float) -> KlineBar:
    """Bar i opens at K1 + i bars (i=0 is K1 itself)."""
    return KlineBar(seq=0, ts_open=float(K1 + i * TF_MS), open=low, high=high, low=low, close=low, volume=1.0)


def record(decision: dict) -> dict:
    return {
        "meta": {"timeframe": "15m", "timestamp_local_ms": 1},  # real-UTC clock: must NOT be used
        "kline_data": [{"ts_open": K1, "open": 1, "high": 1, "low": 1, "close": 1}],
        "stage2_decision": decision,
        "shadow_scenarios": [{"lane": "no_cap", "stage2_decision": decision}],
    }


SHORT = {
    "order_type": "限价单", "order_direction": "做空",
    "entry_price": 105.0, "stop_loss_price": 110.0, "take_profit_price": 95.0,
}


def test_pre_decision_bars_cannot_fill_the_order():
    # K1 and the forming bar F (i=1) already traded through entry AND target; they must be ignored.
    old = [bar(-3, high=120, low=90), bar(0, high=120, low=90), bar(1, high=120, low=90)]
    fwd = [bar(2, high=100, low=99), bar(3, high=101, low=99)]  # never reaches 105
    out = refresh_record_shadow_sim(record(SHORT), old + fwd)
    assert out["shadow_scenarios"][0]["sim"]["outcome"] == "expired"


def test_post_decision_bars_do_fill():
    fwd = [bar(2, high=106, low=100), bar(3, high=104, low=94)]
    out = refresh_record_shadow_sim(record(SHORT), [bar(0, high=1, low=1)] + fwd)
    sim = out["shadow_scenarios"][0]["sim"]
    assert sim["outcome"] == "target"


def test_bars_from_kline_dicts_have_seq():
    rows = [{"ts_open": K1 + i, "open": 1, "high": 2, "low": 1, "close": 1} for i in (2, 1, 0)]
    bars = _bars_from_kline_dicts(rows)
    assert len(bars) == 3 and [b.seq for b in bars] == [3, 2, 1]
