from types import SimpleNamespace

import numpy as np
import pytest

from pa_engine.config import Params, with_overrides
from pa_engine.core.types import Signal
from pa_engine.data.store import SymbolSpec
from pa_engine.exec.sim_broker import SimBroker
from tests.engine.helpers import frame

DAY = 86_400_000


def run(side=1, money=False, commission=0, overnight=0, slip=0, exit_idx=2):
    bars = frame([(100, 100.1, 99.9, 100)] * 4, tf_ms=900_000, t0=10 * DAY - 900_000)
    bars.ts_server = bars.ts - 900_000  # broker midnight differs from UTC
    p = with_overrides(Params(version="t"), {"costs.default_spread": 0, "costs.slippage_atr": slip,
        "costs.commission_per_lot": commission, "costs.overnight_long_per_lot": overnight,
        "costs.overnight_short_per_lot": overnight})
    spec = SymbolSpec("TEST")
    b = SimBroker(p, bars, SimpleNamespace(atr=np.array([2., 3., 99., 99.])), spec=spec, equity=1000 if money else None)
    sig = Signal(id="s", setup="t", side=side, entry_type="market", entry=100, stop=100-side*2,
                 tp1=100+side*2, tp_remote=100+side*6, ts=int(bars.ts[0]), expires_ts=int(bars.ts[-1])+DAY)
    if money:
        sig.meta.update(lots=0.2, partial_lots=0.1)
    b.place(sig)
    b.process_bar(0)
    b._i = exit_idx
    b.close_position(b.positions()[0].id, "time")
    return b, b.trades[0]


@pytest.mark.parametrize("side,rate", [(1, 4), (-1, -4)])
def test_costs_are_net_in_r_and_equity(side, rate):
    b, t = run(side, money=True, commission=6, overnight=rate)
    assert t.meta["overnight_days"] == 1
    assert t.meta["gross_r"] == pytest.approx(0)
    assert t.meta["cost_r"] == pytest.approx((6 + rate) / 200)
    assert t.r == pytest.approx(-(6 + rate) / 200)
    assert b.equity == pytest.approx(1000 - (6 + rate) * 0.2)


def test_zero_cost_and_r_mode():
    _, t = run()
    assert t.r == t.meta["gross_r"] == 0
    _, t = run(commission=10, overnight=2)
    assert t.r == pytest.approx(-12 / 200)
    assert t.meta["costs_included_in_r"]
    from pa_engine.backtest.runner import trades_frame
    row = trades_frame([t]).iloc[0]
    assert row.costs_included and row.costs_per_lot == 12
    assert row.gross_r == 0


@pytest.mark.parametrize("side", [1, -1])
def test_market_close_uses_previous_atr(side):
    _, t = run(side, slip=0.1)
    assert t.exit_price == pytest.approx(100 - side * 0.3)


def test_close_at_midnight_does_not_cross_boundary():
    bars = frame([(100, 101, 99, 100)] * 2, t0=10*DAY-900_000)
    bars.ts_server = bars.ts.copy()
    from pa_engine.exec.costs import per_lot_costs
    from pa_engine.config import CostParams
    pos = SimpleNamespace(fill_idx=0, side=1, legs=[SimpleNamespace(frac=1, exit_idx=0)])
    assert per_lot_costs(CostParams(overnight_long_per_lot=2), bars, pos)[1:] == (0, 0)
    pos.legs = [SimpleNamespace(frac=0.5, exit_idx=0), SimpleNamespace(frac=0.5, exit_idx=1)]
    assert per_lot_costs(CostParams(overnight_long_per_lot=2), bars, pos)[1:] == (1, 0.5)
