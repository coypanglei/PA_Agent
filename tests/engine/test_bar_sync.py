import datetime as dt

import numpy as np
import pytest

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


def test_sync_inserts_only_missing_closed_bars(tmp_path, monkeypatch):
    now = int(dt.datetime(2026, 12, 4, 12, 7, tzinfo=dt.timezone.utc).timestamp())
    monkeypatch.setattr("pa_engine.data.sync.time.time", lambda: now)
    start = (now // 900 - 10) * 900 + 2 * 3600  # winter server clock = UTC+2
    rates = _rates(11, start)  # last row = forming bar
    old = rates_to_df(rates[:4], SPEC.point, drop_forming=False)
    old["close"] = 1.0  # marks bars that must not be overwritten
    save_bars(old.drop(index=2), "XAUUSD", "M15", tmp_path)  # hole at bar 2
    res = sync_bars(FakeMt5(rates), "XAUUSD", "M15", SPEC, full=True, root=tmp_path)
    got = load_df("XAUUSD", "M15", tmp_path)
    assert res["added"] == 7 and len(got) == 10  # hole + bars 4..9; forming bar 10 dropped
    assert (got["close"].iloc[[0, 1, 3]] == 1.0).all() and got["close"].iloc[2] == 2002.0
    assert not res["gap_lost"]


@pytest.mark.parametrize("month, server_offset", [(12, 2), (7, 3)])
def test_incremental_sync_asks_only_for_new_bars(tmp_path, monkeypatch, month, server_offset):
    now = int(dt.datetime(2026, month, 4, 12, 7, tzinfo=dt.timezone.utc).timestamp())
    monkeypatch.setattr("pa_engine.data.sync.time.time", lambda: now)
    # MT5 encodes server wall time, while the store and sync clock use UTC.
    start_utc = (now // 900 - 10) * 900
    start = start_utc + server_offset * 3600
    rates = _rates(11, start)
    save_bars(rates_to_df(rates[:8], SPEC.point, drop_forming=False), "XAUUSD", "M15", tmp_path)
    mt5 = FakeMt5(rates)
    res = sync_bars(mt5, "XAUUSD", "M15", SPEC, root=tmp_path)
    assert mt5.asked == 6 and res["added"] == 2
    got = load_df("XAUUSD", "M15", tmp_path)
    assert list(got["ts"]) == list((start_utc + np.arange(10) * 900) * 1000)
    assert list(got["ts_server"]) == list((start + np.arange(10) * 900) * 1000)
    assert not res["gap_lost"]
