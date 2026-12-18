"""Money input contracts for legacy nominal R and placement-sized real R."""
from __future__ import annotations

import pandas as pd
import pytest

from pa_engine.backtest.money import MoneyConfig, simulate_money
from pa_engine.data.store import SymbolSpec

from tests.engine.test_money_reconcile import _trade

SPEC = SymbolSpec("XAUUSD")


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("sim_meta", [{}, {"sim_lots": None}, {"sim_lots": float("nan")}, {"sim_lots": 0.0}])
def test_legacy_nominal_r_uses_rounded_real_legs(side, sim_meta):
    trade = _trade(side=side, init_sl=2000 - side * 5,
                   tp1_exit=2000 + side * 5, runner_exit=2000 + side * 10,
                   exit_price=2000 + side * 7.5, r=1.5, **sim_meta)
    row = simulate_money(pd.DataFrame([trade]), SPEC, MoneyConfig(start_equity=2600)).iloc[0]
    # Nominal 50/50 R is 1.5. The real split is 0.02/0.03 lots.
    assert (row.lots, row.partial_lots, row.risk_money, row.pnl) == (0.05, 0.02, 25.0, 40.0)
    assert row.r_money == pytest.approx(1.6)
    assert row.equity_after == 2640.0


@pytest.mark.parametrize("stop, total, partial, expected", [(15.0, 0.02, 0.01, 15.0), (30.0, 0.01, 0.0, 0.0)])
def test_legacy_minimum_lot_bump_and_unsplittable_runner(stop, total, partial, expected):
    trade = _trade(init_sl=2000 - stop, tp1_exit=2000 + stop, runner_exit=2000, r=0.5)
    row = simulate_money(pd.DataFrame([trade]), SPEC, MoneyConfig(start_equity=2600)).iloc[0]
    assert (row.lots, row.partial_lots, row.pnl) == (total, partial, expected)


@pytest.mark.parametrize("missing", [None, float("nan"), "absent"])
def test_legacy_missing_leg_prices_fall_back_to_final_exit(missing):
    trade = _trade(exit_price=1995.0, r=-1.0)
    if missing == "absent":
        trade.pop("tp1_exit")
        trade.pop("runner_exit")
    else:
        trade.update(tp1_exit=missing, runner_exit=missing)
    row = simulate_money(pd.DataFrame([trade]), SPEC, MoneyConfig(start_equity=2600)).iloc[0]
    assert row.pnl == -25.0


@pytest.mark.parametrize("side", [1, -1])
@pytest.mark.parametrize("stages", [2, 4])
def test_placement_sized_r_retains_actual_leg_weighting(side, stages):
    # The 0.02 lot TP1 and three 0.01 lot exits produce 1.4R in four stages.
    legs = [(0.02, 1.0), (0.03, 2.0)] if stages == 2 else [(0.02, 1.0), (0.01, 2.0), (0.01, 3.0), (0.01, 0.0)]
    weighted_r = sum(lots * r for lots, r in legs) / 0.05
    trade = _trade(side=side, init_sl=2000 - side * 5, sim_lots=0.05, sim_partial_lots=0.02,
                   r=weighted_r, tp1_exit=None, runner_exit=2000.0, exit_price=2000.0)
    # A different account sizing config must not resize the recorded placement.
    cfg = MoneyConfig(start_equity=10000, risk_pct=2.0, commission_per_lot=8.0)
    row = simulate_money(pd.DataFrame([trade]), SPEC, cfg).iloc[0]
    expected = sum(lots * r * 5 * SPEC.money_per_price_per_lot for lots, r in legs) - 0.05 * 8.0
    assert (row.lots, row.partial_lots, row.risk_money) == (0.05, 0.02, 25.0)
    assert row.pnl == pytest.approx(expected)
    assert row.r_money == pytest.approx(expected / 25)
    assert row.equity_after == pytest.approx(cfg.start_equity + expected)


@pytest.mark.parametrize("partial", [None, float("nan")])
def test_placement_sized_r_does_not_require_partial_metadata(partial):
    trade = _trade(sim_lots=0.05, sim_partial_lots=partial, r=0.4)
    row = simulate_money(pd.DataFrame([trade]), SPEC, MoneyConfig()).iloc[0]
    assert row.partial_lots == 0.0
    assert row.pnl == 10.0


def test_money_contract_is_selected_per_row_in_mixed_frame():
    legacy = _trade()
    sized = _trade(signal_id="b", sim_lots=0.05, sim_partial_lots=0.02, r=1.4)
    rows = simulate_money(pd.DataFrame([legacy, sized]), SPEC, MoneyConfig(start_equity=2600))
    assert list(rows.pnl) == [10.0, 35.0]


def test_legacy_commission_and_margin_rejection_are_preserved():
    trades = pd.DataFrame([_trade()])
    row = simulate_money(trades, SPEC, MoneyConfig(start_equity=2600, commission_per_lot=8)).iloc[0]
    assert row.pnl == 9.6
    assert row.r_money == pytest.approx(9.6 / 25.0)
    rejected = simulate_money(trades, SPEC, MoneyConfig(start_equity=2600, leverage=1)).iloc[0]
    assert rejected.skipped.startswith("no_free_margin")
    assert rejected.pnl == 0.0 and rejected.equity_after == 2600.0
