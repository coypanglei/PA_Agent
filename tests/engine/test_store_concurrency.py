"""Small temporary parquet tests. No terminal or real history is accessed."""
import multiprocessing as mp
import time
from pathlib import Path

import pandas as pd
import pytest

from pa_engine.data.file_lock import file_lock
from pa_engine.data.store import COLUMNS, SymbolSpec, load_df, merge_save, save_bars
from pa_engine.data.sync import sync_bars


def _bars(timestamps, close=1.0):
    return pd.DataFrame({
        "ts": timestamps, "ts_server": timestamps,
        "open": close, "high": close + 1, "low": close - 1,
        "close": close, "volume": 10.0, "spread": 0.01,
    }, columns=COLUMNS)


class _FakeMt5:
    TIMEFRAME_M15 = 15

    def copy_rates_from_pos(self, *args):
        return None


def _writer(root, mode, timestamp, ready, start, done):
    # Delay the read inside the transaction to expose lost updates if the lock
    # is removed. spawn gives each writer a genuinely independent interpreter.
    import pa_engine.data.sync as sync

    original_read = pd.read_parquet

    def slow_read(*args, **kwargs):
        result = original_read(*args, **kwargs)
        time.sleep(0.15)
        return result

    pd.read_parquet = slow_read
    ready.put(timestamp)
    if not start.wait(15):
        raise RuntimeError("writer start timed out")
    frame = _bars([timestamp], close=float(timestamp))
    if mode == "merge":
        merge_save(frame, "TEST", "M15", Path(root))
    else:
        sync.rates_to_df = lambda *args: frame
        sync.sync_bars(_FakeMt5(), "TEST", "M15", SymbolSpec("TEST"),
                       full=True, root=Path(root))
    done.put(timestamp)


def _finish(processes):
    for process in processes:
        process.join(20)
    for process in processes:
        if process.is_alive():
            process.terminate()
            process.join(5)
            pytest.fail("storage writer deadlocked")
        assert process.exitcode == 0


@pytest.mark.parametrize("modes", [("merge", "merge"), ("sync", "sync"), ("merge", "sync")])
def test_spawned_writers_keep_all_rows(tmp_path, modes):
    save_bars(_bars([0]), "TEST", "M15", tmp_path)
    ctx = mp.get_context("spawn")
    ready, done, start = ctx.Queue(), ctx.Queue(), ctx.Event()
    processes = [ctx.Process(target=_writer, args=(str(tmp_path), mode, i, ready, start, done))
                 for i, mode in enumerate(modes, 1)]
    try:
        for process in processes:
            process.start()
        assert {ready.get(timeout=15), ready.get(timeout=15)} == {1, 2}
        start.set()
        _finish(processes)
        assert {done.get(timeout=2), done.get(timeout=2)} == {1, 2}
        got = load_df("TEST", "M15", tmp_path)
        assert got["ts"].tolist() == [0, 1, 2]
        assert got["close"].tolist() == [1.0, 1.0, 2.0]
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(5)


def test_writer_waits_for_process_lock(tmp_path):
    ctx = mp.get_context("spawn")
    ready, done, start = ctx.Queue(), ctx.Queue(), ctx.Event()
    process = ctx.Process(target=_writer, args=(str(tmp_path), "merge", 1, ready, start, done))
    try:
        with file_lock(tmp_path / "TEST_M15.parquet"):
            process.start()
            assert ready.get(timeout=15) == 1
            start.set()
            time.sleep(0.4)
            assert process.is_alive()
            assert not (tmp_path / "TEST_M15.parquet").exists()
        _finish([process])
        assert done.get(timeout=2) == 1
        assert load_df("TEST", "M15", tmp_path)["ts"].tolist() == [1]
    finally:
        if process.is_alive():
            process.terminate()
            process.join(5)


def test_sync_fills_hole_without_overwriting_then_merge_keeps_last(tmp_path, monkeypatch):
    save_bars(_bars([0, 1800000], close=7.0), "TEST", "M15", tmp_path)
    incoming = _bars([0, 900000, 1800000], close=99.0)
    monkeypatch.setattr("pa_engine.data.sync.rates_to_df", lambda *args: incoming)
    result = sync_bars(_FakeMt5(), "TEST", "M15", SymbolSpec("TEST"), full=True, root=tmp_path)
    assert result["added"] == 1
    got = load_df("TEST", "M15", tmp_path)
    assert got["ts"].tolist() == [0, 900000, 1800000]
    assert got["close"].tolist() == [7.0, 99.0, 7.0]
    assert sync_bars(_FakeMt5(), "TEST", "M15", SymbolSpec("TEST"), full=True, root=tmp_path)["added"] == 0
    merged = merge_save(pd.concat([_bars([0], 11.0), _bars([0], 12.0)]),
                        "TEST", "M15", tmp_path)
    assert merged["close"].tolist() == [12.0, 99.0, 7.0]


def test_lock_timeout_does_not_block_trading_indefinitely(tmp_path):
    path = tmp_path / "TEST_M15.parquet"
    with file_lock(path):
        with pytest.raises(TimeoutError):
            with file_lock(path, timeout_s=0.05, poll_interval=0.01):
                pytest.fail("overlapping lock acquired")
    with file_lock(path, timeout_s=0.1):
        pass


def test_lock_released_after_exception(tmp_path):
    path = tmp_path / "TEST_M15.parquet"
    with pytest.raises(RuntimeError), file_lock(path):
        raise RuntimeError("transaction failed")
    with file_lock(path):
        assert Path(str(path) + ".lock").exists()
