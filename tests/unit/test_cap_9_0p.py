"""Tests for §9.0P cap guard and 1h HTF filter."""
from __future__ import annotations

from pa_agent.ai.cap_9_0p import apply_9_0p_cap_guard, program_htf_filter_state
from pa_agent.ai.prompt_assembler import PromptAssembler
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame


def _bull_trend_frame(tf: str = "1h", n: int = 8) -> KlineFrame:
    """Newest-first strong bull trend bars (for spike_detection)."""
    base = 2600.0
    bars = []
    for i in range(n):
        o = base + i * 5
        c = o + 4.5
        bars.append(
            KlineBar(
                seq=i + 1,
                ts_open=float(1_700_000_000 - i * 3600),
                open=o,
                high=c + 0.5,
                low=o - 0.2,
                close=c,
                volume=1000.0,
                closed=(i != 0),
            )
        )
    atr = tuple(3.0 for _ in range(n))
    return KlineFrame(
        symbol="XAUUSD",
        timeframe=tf,
        bars=tuple(bars),
        indicators=IndicatorBundle(ema20=tuple(base for _ in range(n)), atr14=atr),
        snapshot_ts_local_ms=1_700_000_000_000,
    )


def test_htf_bull_spike_caps_short_side() -> None:
    htf = _bull_trend_frame("1h")
    state = program_htf_filter_state(htf)
    assert state.short_cap_reason is not None
    assert "1h" in state.short_cap_reason


def test_apply_cap_guard_blocks_short_under_htf_only() -> None:
    frame_15m = _bull_trend_frame("15m", n=5)
    htf = _bull_trend_frame("1h")
    stage1 = {
        "cycle_position": "trading_range",
        "direction": "bearish",
        "climax_risk": "none",
    }
    stage2 = {
        "decision": {
            "order_type": "限价单",
            "order_direction": "卖出",
            "entry_price": 2650.0,
            "stop_loss_price": 2660.0,
            "take_profit_price": 2640.0,
            "take_profit_price_2": 2630.0,
            "reasoning": "测试",
        },
        "terminal": {"outcome": "trade", "node_id": "11", "label": "x"},
    }
    ms = {
        "schema": "MarketStateV1",
        "allowed_order_sides": ["wait"],
        "short_cap_reason": "1h 程序上涨尖峰",
    }
    out = apply_9_0p_cap_guard(
        stage2,
        stage1_json=stage1,
        kline_frame=frame_15m,
        htf_frame=htf,
        market_state=ms,
    )
    assert out["decision"]["order_type"] == "不下单"
    assert "1h" in (out["decision"].get("reasoning") or "")


def test_stage2_prompt_includes_htf_block() -> None:
    htf = _bull_trend_frame("1h")
    text = PromptAssembler._render_planned_limit_hint(
        {"cycle_position": "trending_tr", "direction": "bearish"},
        _bull_trend_frame("15m", n=5),
        htf,
    )
    assert "1h" in text or "上位" in text