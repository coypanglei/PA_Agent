import pandas as pd
import pytest

from pa_engine.backtest.money import MoneyConfig, simulate_money
from pa_engine.data.store import SymbolSpec


@pytest.mark.parametrize("sized", [False, True])
def test_explicit_costs_are_charged_once(sized):
    # 0.05 lots, price gain 2, per-lot net cost 10 -> 10 - 0.5 = 9.5.
    row = dict(signal_id="a", entry_ts=0, exit_ts=900000, entry=2000., init_sl=1995.,
               side=1, exit_price=2002., runner_exit=2002., tp1_exit=None, r=0.38,
               costs_included=True, costs_per_lot=10.0)
    if sized:
        row.update(sim_lots=0.05, sim_partial_lots=0.)
    out = simulate_money(pd.DataFrame([row]), SymbolSpec("XAUUSD"),
                         MoneyConfig(start_equity=2600., tp1_frac=0., commission_per_lot=10.))
    assert out.iloc[0].pnl == 9.5
