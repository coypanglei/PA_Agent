"""Unit tests for QMT symbol/timeframe mapping."""
from __future__ import annotations

import pandas as pd

from pa_agent.data.qmt_symbol import ashare_symbol_to_qmt_code, pa_timeframe_to_qmt_period
from pa_agent.data.qmt_xtdata_source import qmt_dataframe_to_rows_asc, qmt_stime_to_ts_ms


def test_ashare_symbol_to_qmt_code():
    assert ashare_symbol_to_qmt_code("600519") == "600519.SH"
    assert ashare_symbol_to_qmt_code("000001") == "000001.SZ"
    assert ashare_symbol_to_qmt_code("sh000300") == "000300.SH"
    assert ashare_symbol_to_qmt_code("000300") == "000300.SH"
    assert ashare_symbol_to_qmt_code("399006") == "399006.SZ"


def test_pa_timeframe_to_qmt_period():
    assert pa_timeframe_to_qmt_period("15m") == "15m"
    assert pa_timeframe_to_qmt_period("1M") == "1mon"


def test_qmt_stime_to_ts_ms():
    ts = qmt_stime_to_ts_ms("20250928103000")
    assert ts > 1_700_000_000_000


def test_qmt_dataframe_to_rows_asc():
    df = pd.DataFrame(
        {
            "stime": ["20250928093000", "20250928100000"],
            "open": [10.0, 10.5],
            "high": [10.2, 10.8],
            "low": [9.9, 10.4],
            "close": [10.1, 10.7],
            "volume": [1000.0, 1200.0],
            "amount": [0.0, 0.0],
        }
    )
    rows = qmt_dataframe_to_rows_asc(df)
    assert len(rows) == 2
    assert rows[0]["open"] == 10.0
    assert rows[1]["close"] == 10.7
    assert rows[1]["pct_chg"] is not None
