from pa_agent.backtest.history import forward_bars_after_ms, scale_fill_bars
from pa_agent.backtest.simulator import TradeOutcome, simulate_trade_on_bars
from pa_agent.data.base import KlineBar


def _bar(ts: int, o: float, h: float, l: float, c: float) -> KlineBar:
    return KlineBar(seq=1, ts_open=ts, open=o, high=h, low=l, close=c, volume=1.0)


def test_forward_bars_after_ms():
    bars = [_bar(1000, 1, 1, 1, 1), _bar(2000, 1, 1, 1, 1), _bar(3000, 1, 1, 1, 1)]
    assert [b.ts_open for b in forward_bars_after_ms(bars, 2000)] == [2000, 3000]


def test_scale_fill_bars_15m_to_5m():
    assert scale_fill_bars(900_000, 300_000, 40) == 120


def test_limit_no_target_on_fill_bar():
    # Fill on bar0; bar0 low would hit TP but exit is deferred to bar1+
    bars = [
        _bar(1000, 9.5, 10.2, 7.5, 9.0),
        _bar(2000, 9.0, 9.2, 8.5, 9.1),  # does not reach tp 8 on this bar either
    ]
    sim = simulate_trade_on_bars(
        order_type="限价单",
        direction="做空",
        entry=10.0,
        stop=12.0,
        take_profit=8.0,
        forward_bars=bars,
    )
    assert sim.outcome == TradeOutcome.OPEN