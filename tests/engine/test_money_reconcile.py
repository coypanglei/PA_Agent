from __future__ import annotations

import pandas as pd

from pa_engine.backtest.html_report import render_backtest
from pa_engine.backtest.money import MoneyConfig, money_metrics, monthly, simulate_money
from pa_engine.backtest.reconcile import LiveLog, reconcile, render_reconcile
from pa_engine.backtest.report import summarize
from pa_engine.backtest.runner import run_backtest
from pa_engine.config import Params, with_overrides
from pa_engine.data.store import SymbolSpec

from tests.engine.helpers import T0, random_walk

SPEC = SymbolSpec("XAUUSD")


def _trade(**kw):
    base = dict(signal_id="a", trade_id="a", setup="range_fade", side=1, signal_ts=T0, entry_ts=T0, exit_ts=T0 + 900_000,
                entry=2000.0, init_sl=1995.0, exit_price=2002.5, r=0.5, exit_reason="tp1+be",
                tp1=2005.0, tp_remote=2015.0, tp1_frac=0.5, tp1_exit=2005.0, runner_exit=2000.0)
    base.update(kw)
    return base


def test_money_values_each_part_at_its_own_exit():
    cfg = MoneyConfig(start_equity=2600, risk_pct=1.0, tp1_frac=0.5, max_overshoot=1.5)
    t = pd.DataFrame([
        _trade(),  # 0.05 lots: 0.02 at TP1 (+5) and 0.03 at breakeven
        _trade(signal_id="b", entry_ts=T0 + 2 * 900_000, exit_ts=T0 + 3 * 900_000, side=-1, entry=2000.0, init_sl=2005.0,
               exit_price=2005.0, r=-1.0, exit_reason="sl", tp1_exit=2005.0, runner_exit=2005.0),
        _trade(signal_id="c", entry_ts=T0 + 4 * 900_000, init_sl=1940.0),  # $60 stop: over the 1.5x cap
    ])
    m = simulate_money(t, SPEC, cfg)
    a, b, c = (m[m["signal_id"] == k].iloc[0] for k in "abc")
    assert (a["lots"], a["partial_lots"], a["pnl"]) == (0.05, 0.02, 10.0)
    assert b["equity_before"] == 2610.0 and b["lots"] == 0.05 and b["pnl"] == -25.0
    assert c["skipped"].startswith("min_lot_overshoot") and c["pnl"] == 0
    mt = money_metrics(m, cfg, weeks=1.0)
    assert mt["net_profit"] == -15.0 and mt["trades"] == 2 and mt["skipped"] == 1 and mt["payoff_ratio"] == 0.4
    assert list(monthly(m, 8.0)["trades"]) == [2]


def test_max_dd_pct_is_the_deepest_percentage_not_the_largest_money_drawdown():
    # 1000 -> 800 is -20%; 3000 -> 2500 is the bigger money drawdown but only -16.7%.
    pnls = [-200.0, 2200.0, -500.0]
    m = pd.DataFrame({"exit_ts": [1, 2, 3], "pnl": pnls, "skipped": "", "risk_pct_actual": 1.0, "entry_ts": [0, 1, 2],
                      "lots": 0.01, "risk_money": 10.0, "partial_lots": 0.0, "notional": 0.0, "margin": 0.0,
                      "margin_used": 0.0, "equity_before": 1000.0, "margin_level": None, "eff_leverage": None})
    mt = money_metrics(m, MoneyConfig(start_equity=1000.0), weeks=1.0)
    assert mt["max_dd_money"] == 500.0
    assert mt["max_dd_pct"] == 20.0
    assert mt["dd_pct_at_max_money"] == round(500 / 3000 * 100, 2)


def _params():
    return with_overrides(Params(version="t"), {"session.flat_at": None, "session.entry_start": "00:00",
                                                 "session.entry_end": "23:59"})


def test_reconcile_identical_live_log_matches_exactly():
    bars = random_walk(2500, seed=11)
    p = _params()
    start, end = int(bars.ts[1000]), int(bars.ts[-1]) + bars.tf_ms
    res = run_backtest(p, bars, start_ms=start, end_ms=end, keep_events=True)
    assert len(res.trades) > 5
    live = LiveLog(bars=[int(x) for x in bars.ts[1000:]])
    live.signals = {e["id"]: e for e in res.events if e["kind"] in ("placed", "blocked")}
    live.trades = {r["signal_id"]: {**r, "meta": {"money": 1.0}} for r in res.trades.to_dict("records")}
    rec = reconcile(p, live, SPEC, MoneyConfig(), bars=bars)
    assert rec["signals_ok"]
    assert (rec["trades"]["状态"] == "两边都有").all()
    assert rec["avg_slip_r"] == 0 and rec["avg_r_diff"] == 0
    first = next(iter(live.trades))
    live.trades[first] = {**live.trades[first], "entry": live.trades[first]["entry"] + live.trades[first]["side"] * 0.5}
    live.signals.pop(next(iter(live.signals)))
    rec2 = reconcile(p, live, SPEC, MoneyConfig(), bars=bars)
    assert not rec2["signals_ok"] and rec2["avg_slip_r"] < 0
    assert "对账" in render_reconcile(p, rec2)


def test_backtest_html_renders():
    bars = random_walk(2500, seed=3)
    p = _params()
    res = run_backtest(p, bars, start_ms=int(bars.ts[400]), end_ms=int(bars.ts[-1]) + bars.tf_ms)
    cfg = MoneyConfig()
    m = simulate_money(res.trades, SPEC, cfg)
    page = render_backtest(summarize(res), m, money_metrics(m, cfg, 10.0), monthly(m, 8.0), cfg=cfg, tz_hours=8.0)
    assert page.startswith("<!doctype html>") and "净值曲线" in page and "逐笔明细" in page
