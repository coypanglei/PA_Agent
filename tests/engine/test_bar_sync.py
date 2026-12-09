import time

import numpy as np

from pa_engine.data.mt5_history import rates_to_df
from pa_engine.data.store import SymbolSpec, load_df, save_bars
from pa_engine.data.sync import sync_bars

SPEC = SymbolSpec("XAUUSD")
DT = np.dtype([("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"), ("close", "<f8"),
               ("tick_volume", "<i8"), ("spread", "<i4"), ("real_volume", "<i8")])


def _rates(n: int, start_s: int) -> np.ndarray:
    a = np.zeros(n, DT)
    a["time"] = start_s + np.arange(n) * 900
    a["open"] = a["high"] = a["low"] = a["close"] = 2000.0 + np.arange(n)
    a["high"] += 1
    a["low"] -= 1
    return a


class FakeMt5:
    TIMEFRAME_M15 = 15

    def __init__(self, rates):
        self.rates = rates
        self.asked = None

    def copy_rates_from_pos(self, symbol, tf, pos, n):
        self.asked = n
        return self.rates[-n:]


def test_sync_inserts_only_missing_closed_bars(tmp_path):
    start = (int(time.time()) // 900 - 10) * 900
    rates = _rates(11, start)  # last row = forming bar
    old = rates_to_df(rates[:4], SPEC.point, drop_forming=False)
    old["close"] = 1.0  # marks bars that must not be overwritten
    save_bars(old.drop(index=2), "XAUUSD", "M15", tmp_path)  # hole at bar 2
    res = sync_bars(FakeMt5(rates), "XAUUSD", "M15", SPEC, full=True, root=tmp_path)
    got = load_df("XAUUSD", "M15", tmp_path)
    assert res["added"] == 7 and len(got) == 10  # hole + bars 4..9; forming bar 10 dropped
    assert (got["close"].iloc[[0, 1, 3]] == 1.0).all() and got["close"].iloc[2] == 2002.0
    assert not res["gap_lost"]


def test_incremental_sync_asks_only_for_new_bars(tmp_path):
    start = (int(time.time()) // 900 - 10) * 900
    rates = _rates(11, start)
    save_bars(rates_to_df(rates[:8], SPEC.point, drop_forming=False), "XAUUSD", "M15", tmp_path)
    mt5 = FakeMt5(rates)
    res = sync_bars(mt5, "XAUUSD", "M15", SPEC, root=tmp_path)
    assert mt5.asked < 10 and res["added"] == 2
