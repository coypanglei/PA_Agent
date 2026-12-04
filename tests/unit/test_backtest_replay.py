from datetime import datetime, timedelta

from pa_agent.backtest.replay import collapse_plans, replay_plans, summarize
from pa_agent.backtest.trade_records import TradeSignal
from pa_agent.data.base import KlineBar


def _sig(minute: int, entry: float, stop: float, tp: float) -> TradeSignal:
    return TradeSignal(
        record_time=datetime(2026, 10, 12, 14, 0) + timedelta(minutes=minute),
        symbol="XAUUSD",
        timeframe="15m",
        order_type="限价单",
        order_direction="做空",
        entry_price=entry,
        stop_loss_price=stop,
        take_profit_price=tp,
    )


def _bar(minute: int, o: float, h: float, l: float, c: float) -> KlineBar:
    ts = int((datetime(2026, 10, 12, 14, 0) + timedelta(minutes=minute)).timestamp() * 1000)
    return KlineBar(seq=1, ts_open=ts, open=o, high=h, low=l, close=c, volume=1, closed=True)


def test_collapse_merges_rewrites_and_splits_on_price():
    rows = [
        _sig(32, 100, 103, 96),
        _sig(47, 100, 102.8, 96),
        _sig(62, 90, 93, 86),
    ]
    plans = collapse_plans(rows, max_gap=timedelta(hours=6))
    assert len(plans) == 2
    assert plans[0].repeats == 2
    assert plans[0].signal.entry_price == 100
    assert plans[1].signal.entry_price == 90


def test_one_position_skips_plans_until_exit():
    # Decision at 14:32 uses the bar that closed at 14:30 (opened 14:15).
    # Short limit 10 fills on 14:30 bar, target 8 hits on 14:45, so the 14:40 plan is skipped.
    signals = [
        _sig(32, 10, 12, 8),
        _sig(40, 20, 22, 16),
    ]
    bars = [
        _bar(0, 9.2, 9.4, 9.0, 9.2),
        _bar(15, 9.2, 9.6, 9.1, 9.4),
        _bar(30, 9.4, 10.4, 9.2, 9.6),
        _bar(45, 9.6, 9.7, 7.5, 8.0),
        _bar(60, 8.0, 8.2, 7.8, 8.1),
    ]
    plans = collapse_plans(signals)
    rows = replay_plans(plans, bars, "15m", max_fill_bars=40)
    assert rows[0]["outcome"] == "target"
    assert rows[0]["pnl_r"] is not None and rows[0]["pnl_r"] > 0
    assert rows[1]["outcome"] == "skipped"
    summary = summarize(2, rows)
    assert summary["filled"] == 1
    assert summary["skipped_open"] == 1
    assert summary["sum_r"] > 0


def test_unfilled_plan_is_replaced_by_the_next_one():
    signals = [
        _sig(32, 20, 22, 16),
        _sig(50, 10, 12, 8),
    ]
    bars = [
        _bar(0, 9.0, 9.2, 8.8, 9.0),
        _bar(15, 9.0, 9.4, 8.9, 9.2),
        _bar(30, 9.2, 9.5, 9.0, 9.3),
        _bar(45, 9.3, 10.5, 9.1, 9.4),
        _bar(60, 9.4, 9.6, 7.6, 8.0),
    ]
    rows = replay_plans(collapse_plans(signals), bars, "15m", max_fill_bars=40)
    assert rows[0]["outcome"] == "replaced"
    assert rows[1]["outcome"] == "target"
