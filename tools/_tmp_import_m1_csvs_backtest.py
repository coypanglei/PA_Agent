"""Import Desktop year M1 CSVs, run v004 (LLM off) with M1, save+open report.

Beijing 04:00-07:00 is already outside v004 entry window (09:00-15:00); noted in params.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_engine.backtest.api import DataSet, backtest, money_config
from pa_engine.backtest.registry import run_dir
from pa_engine.config import load_params, with_overrides
from pa_engine.data.store import COLUMNS, HISTORY_DIR, bars_path, save_bars

CSV_FILES = [
    Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2021年_1min.csv"),
    Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2022年_1min.csv"),
    Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2023年_1min.csv"),
    Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2024年_1min.csv"),
    Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2025年_1min.csv"),
    Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2026年1月至今日_1min.csv"),
]
BACKUP = HISTORY_DIR / "XAUUSD_M1.parquet.bak_before_allyears_20261205"


def load_one(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    utc = pd.to_datetime(raw["datetime_utc"], utc=True)
    ts = (utc.astype("int64") // 1_000_000).astype(np.int64)
    return pd.DataFrame(
        {
            "ts": ts,
            "ts_server": ts,
            "open": raw["open"].astype(float),
            "high": raw["high"].astype(float),
            "low": raw["low"].astype(float),
            "close": raw["close"].astype(float),
            "volume": raw["volume"].astype(float),
            "spread": 0.0,
        }
    )


def import_all() -> tuple[int, int]:
    parts = []
    for p in CSV_FILES:
        if not p.exists():
            raise FileNotFoundError(p)
        df = load_one(p)
        print(f"  {p.name}: {len(df):,}  {pd.to_datetime(df.ts.min(), unit='ms', utc=True)} -> {pd.to_datetime(df.ts.max(), unit='ms', utc=True)}")
        parts.append(df)
    all_df = pd.concat(parts, ignore_index=True)
    all_df = all_df[COLUMNS].sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    print(
        f"merged {len(all_df):,}  {pd.to_datetime(all_df.ts.min(), unit='ms', utc=True)} -> "
        f"{pd.to_datetime(all_df.ts.max(), unit='ms', utc=True)}"
    )
    m1_path = bars_path("XAUUSD", "M1")
    if m1_path.exists() and not BACKUP.exists():
        shutil.copy2(m1_path, BACKUP)
        print("backed up", BACKUP)
    save_bars(all_df, "XAUUSD", "M1")
    print("saved", m1_path)
    return int(all_df.ts.iloc[0]), int(all_df.ts.iloc[-1]) + 60_000


def main() -> int:
    print("=== import M1 CSVs ===")
    start_ms, end_ms = import_all()
    # Align period strings to UTC calendar dates covering the data
    start = pd.to_datetime(start_ms, unit="ms", utc=True).strftime("%Y-%m-%d")
    end = pd.to_datetime(end_ms, unit="ms", utc=True).strftime("%Y-%m-%d")
    # end exclusive in period_bounds via Timestamp midnight — bump end day
    end_excl = (pd.to_datetime(end_ms, unit="ms", utc=True) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    period = f"{start}..{end_excl}"
    print(f"=== backtest v004 LLM off  period={period} ===")
    print("session: v004 entry 09:00-15:00 BJ → already skips 04:00-07:00 BJ (no new entries)")

    base = load_params("v004")
    p = with_overrides(base, {}).model_copy(
        update={
            "version": "v004",
            "note": (
                (base.note or "")
                + " | M1=Desktop year CSVs 2021-2026; LLM off; "
                "BJ 04:00-07:00 skipped via entry window 09:00-15:00."
            ),
        }
    )
    assert p.llm.context == "off" and p.llm.tp1 == "off" and p.llm.veto == "off"
    assert p.session.entry_start == "09:00" and p.session.entry_end == "15:00"

    ds = DataSet.load("XAUUSD", use_m1=True)
    print(f"m15={len(ds.bars):,} m1={len(ds.m1):,} cov window start/end ms {start_ms} {end_ms}")
    _, summary, run_id = backtest(
        ds,
        p,
        period,
        money=money_config(p, equity=2700.0, leverage=100.0),
    )
    o, m = summary["overall"], summary["money"]
    report = run_dir(run_id) / "report.html"
    print(
        f"run {run_id}: n={o['n']} win={o['win_rate']} exp={o['expectancy_r']}R "
        f"total={o['total_r']}R R/wk={o['r_per_week']} maxDD={o['max_dd_r']}R m1_cov={summary['m1_coverage']}"
    )
    print(
        f"money: {m['start_equity']} -> {m['end_equity']} ({m['return_pct']:+.2f}%), "
        f"maxDD {m['max_dd_pct']}%"
    )
    print("report:", report)
    subprocess.run(["cmd", "/c", "start", "", str(report)], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
