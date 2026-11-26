from pa_agent.backtest.simulator import TradeOutcome, simulate_trade_on_bars
from pa_agent.data.base import KlineBar


def _bar(ts: int, o: float, h: float, l: float, c: float) -> KlineBar:
    return KlineBar(seq=1, ts_open=ts, open=o, high=h, low=l, close=c, volume=1.0)


def test_limit_short_fill_then_target():
    # Short limit at 10: fill when high>=10, TP at 8, SL at 12
    bars = [
        _bar(1000, 9.5, 10.2, 9.0, 9.8),  # fill
        _bar(2000, 9.8, 9.9, 7.5, 8.0),  # hit tp
    ]
    sim = simulate_trade_on_bars(
        order_type="限价单",
        direction="做空",
        entry=10.0,
        stop=12.0,
        take_profit=8.0,
        forward_bars=bars,
    )
    assert sim.outcome == TradeOutcome.TARGET
    assert sim.pnl_r is not None and sim.pnl_r > 0


def test_limit_short_expires_if_no_touch():
    bars = [_bar(1000, 9.0, 9.5, 8.8, 9.1)]
    sim = simulate_trade_on_bars(
        order_type="限价单",
        direction="做空",
        entry=10.0,
        stop=12.0,
        take_profit=8.0,
        forward_bars=bars,
        max_bars_to_fill=5,
    )
    assert sim.outcome == TradeOutcome.EXPIRED


def test_cancel_if_stop_before_fill_short():
    bars = [_bar(1000, 11.0, 12.5, 10.5, 12.0)]  # high hits stop, never reaches entry 10
    sim = simulate_trade_on_bars(
        order_type="限价单",
        direction="做空",
        entry=10.0,
        stop=12.0,
        take_profit=8.0,
        forward_bars=bars,
    )
    assert sim.outcome == TradeOutcome.CANCELLED


def test_short_limit_fills_before_stop_same_bar():
    bars = [_bar(1000, 10.5, 12.0, 10.0, 11.5)]  # high crosses entry then stop
    sim = simulate_trade_on_bars(
        order_type="限价单",
        direction="做空",
        entry=10.0,
        stop=12.0,
        take_profit=8.0,
        forward_bars=bars,
    )
    assert sim.outcome == TradeOutcome.STOP
