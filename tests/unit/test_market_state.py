from __future__ import annotations

from pa_agent.ai.market_state import compute_market_state_v1
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame


def test_market_state_v1_serializes_caps() -> None:
    frame = KlineFrame(
        symbol="XAUUSD",
        timeframe="15m",
        bars=(
            KlineBar(
                seq=1,
                ts_open=1.0,
                open=100.0,
                high=101.0,
                low=99.0,
                close=100.5,
                volume=1.0,
                closed=True,
            ),
        ),
        indicators=IndicatorBundle(ema20=(100.0,), atr14=(1.0,)),
        snapshot_ts_local_ms=1000,
    )
    state = compute_market_state_v1(
        {"cycle_position": "spike", "spike_stage": "active", "direction": "bullish"},
        frame,
        htf_frame=None,
    )
    d = state.to_dict()
    assert d["execution_timeframe"] == "15m"
    assert d["schema"] == "MarketStateV1"
    assert "short" in d["allowed_order_sides"] or "wait" in d["allowed_order_sides"]
    assert d["short_cap_reason"] is not None


def test_render_market_state_block_contains_json() -> None:
    from pa_agent.ai.market_state import render_market_state_v1_prompt_block

    data = {
        "schema": "MarketStateV1",
        "allowed_order_sides": ["wait"],
        "short_cap_reason": "test",
    }
    compact = render_market_state_v1_prompt_block(data, compact_json=True)
    verbose = render_market_state_v1_prompt_block(data, compact_json=False)
    assert "MarketStateV1" in compact
    assert "allowed_order_sides" in compact
    assert len(compact) < len(verbose)