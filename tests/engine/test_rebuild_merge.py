import pandas as pd

from pa_engine.data.store import bars_path, load_df, save_bars
from tools.eng_rebuild_m15_from_m1 import build_tf_from_m1


def _bar(ts, close):
    return {"ts": ts, "ts_server": ts, "open": close, "high": close, "low": close,
            "close": close, "volume": 1.0, "spread": 0.0}


def test_rebuild_preserves_old_m15_outside_new_m1_window(tmp_path, monkeypatch):
    monkeypatch.setattr("pa_engine.data.store.HISTORY_DIR", tmp_path)
    monkeypatch.setattr("pa_engine.data.store.bars_path", lambda symbol, tf, root=None: tmp_path / f"{symbol}_{tf}.parquet")
    old_ts = 1_704_067_200_000  # 2024-01-01: gap year in new M1 import
    new_ts = 1_577_836_800_000  # 2020-01-01: newly reconstructed M1 window
    old = pd.DataFrame([_bar(old_ts, 100.0)])
    save_bars(old, "TEST", "M15", tmp_path)
    m1 = pd.DataFrame([_bar(new_ts, 90.0)])
    save_bars(m1, "TEST", "M1", tmp_path)
    merged = build_tf_from_m1("TEST", "M15")
    assert sorted(merged["ts"].tolist()) == [new_ts, old_ts]
    assert load_df("TEST", "M15", tmp_path)["ts"].tolist() == [old_ts]


def test_rebuild_prefers_new_m1_on_same_timestamp(tmp_path, monkeypatch):
    monkeypatch.setattr("pa_engine.data.store.HISTORY_DIR", tmp_path)
    monkeypatch.setattr("pa_engine.data.store.bars_path", lambda symbol, tf, root=None: tmp_path / f"{symbol}_{tf}.parquet")
    ts = 1_577_836_800_000
    save_bars(pd.DataFrame([_bar(ts, 100.0)]), "TEST", "M15", tmp_path)
    save_bars(pd.DataFrame([_bar(ts, 90.0)]), "TEST", "M1", tmp_path)
    merged = build_tf_from_m1("TEST", "M15")
    assert len(merged) == 1 and float(merged.iloc[0]["close"]) == 90.0
