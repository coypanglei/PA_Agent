from pa_agent.mt5_bridge.prompt_snapshot import (
    normalize_pa_pending_action,
    render_mt5_broker_state_prompt_block,
)


def test_normalize_pa_pending_action_aliases() -> None:
    assert normalize_pa_pending_action("keep") == "keep"
    assert normalize_pa_pending_action("撤销") == "cancel"
    assert normalize_pa_pending_action(None) == ""


def test_render_mt5_block_lists_pending() -> None:
    snap = {
        "available": True,
        "symbol": "XAUUSD",
        "bid": 4156.0,
        "ask": 4156.3,
        "pending_orders": [
            {
                "ticket": 1,
                "volume": 0.06,
                "price": 4172.0,
                "sl": 4177.78,
                "tp": 0.0,
                "comment": "PA-S",
            }
        ],
        "open_plans": [],
    }
    text = render_mt5_broker_state_prompt_block(snap)
    assert "4172.0" in text
    assert "pa_pending_action" in text
    assert "穿价" in text


def test_render_mt5_block_flags_crossed_pending() -> None:
    # Sell limit below bid = live cross (should not keep as resting limit).
    snap = {
        "available": True,
        "symbol": "XAUUSD",
        "bid": 4153.0,
        "ask": 4153.3,
        "pending_orders": [
            {
                "ticket": 1,
                "type": "ORDER_TYPE_SELL_LIMIT",
                "volume": 0.06,
                "price": 4150.0,
                "sl": 4155.0,
                "tp": 0.0,
                "comment": "PA-S",
            }
        ],
        "open_plans": [],
    }
    text = render_mt5_broker_state_prompt_block(snap)
    assert "现价已穿此挂单价" in text
