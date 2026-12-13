"""One-off: import desktop M1 CSV, compare v004 / +tp1 / +context / +both on M15 vs M1."""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from pa_engine.backtest.api import DataSet, backtest, money_config
from pa_engine.config import ROOT, load_params, with_overrides
from pa_engine.data.store import COLUMNS, HISTORY_DIR, bars_path, frame_from_df, load_frame, save_bars
from pa_engine.llm.bundle import build_llm

CSV_PATH = Path(r"D:\360MoveData\Users\43460\Desktop\XAUUSD_2026年1月至今日_1min.csv")
BACKUP = HISTORY_DIR / "XAUUSD_M1.parquet.bak_before_csv_20261205"
# Match the model key used when the cache was filled (see eng_llm_fill / live).
# Validate fill wrote under buddy; holdout/live under aggregate — buddy has far more hits.
LLM_MODEL = "buddy/deepseek-v4.1-flash"


def import_csv() -> pd.DataFrame:
    raw = pd.read_csv(CSV_PATH)
    # CSV: datetime_bj (Asia/Shanghai wall), datetime_utc with Z
    utc = pd.to_datetime(raw["datetime_utc"], utc=True)
    ts = (utc.astype("int64") // 1_000_000).astype(np.int64)  # ns -> ms
    # Engine store uses UTC ms in ts; ts_server unused by sim when present — keep = ts
    df = pd.DataFrame(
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
    df = df[COLUMNS].sort_values("ts").drop_duplicates("ts", keep="last").reset_index(drop=True)
    print(
        "csv rows",
        len(df),
        pd.to_datetime(df.ts.min(), unit="ms", utc=True),
        "->",
        pd.to_datetime(df.ts.max(), unit="ms", utc=True),
    )
    m1_path = bars_path("XAUUSD", "M1")
    if m1_path.exists() and not BACKUP.exists():
        shutil.copy2(m1_path, BACKUP)
        print("backed up", BACKUP)
    save_bars(df, "XAUUSD", "M1")
    print("saved", m1_path)
    return df


def cache_stats() -> None:
    db = ROOT / "data" / "llm_cache.sqlite"
    c = sqlite3.connect(db)
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    print("cache tables", tables)
    for t in tables:
        n = c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t}: {n}")
        cols = [x[1] for x in c.execute(f"PRAGMA table_info({t})").fetchall()]
        print("   cols", cols)
    c.close()


def period_ms(start: str, end: str | None = None) -> tuple[int, int]:
    a = int(pd.Timestamp(start, tz="UTC").timestamp() * 1000)
    if end is None:
        b = int(pd.Timestamp.utcnow().timestamp() * 1000) + 1
    else:
        b = int(pd.Timestamp(end, tz="UTC").timestamp() * 1000)
    return a, b


def run_one(ds: DataSet, label: str, overrides: dict, start_ms: int, end_ms: int, use_m1: bool):
    base = load_params("v004")
    p = with_overrides(base, overrides).model_copy(update={"version": label})
    money = money_config(p, equity=2700.0, leverage=100.0)
    # custom window via monkey: backtest uses period name; use runner directly
    from pa_engine.backtest.runner import run_backtest
    from pa_engine.backtest.money import simulate_money, money_metrics
    from pa_engine.backtest.api import symbol_spec

    m1 = ds.m1 if use_m1 else None
    bundle = build_llm(p, model=LLM_MODEL)
    res = run_backtest(
        p,
        ds.bars,
        start_ms=start_ms,
        end_ms=end_ms,
        m1=m1,
        features=ds.features(p),
        filters=bundle.filters,
        tp1_hook=bundle.tp1_hook,
    )
    weeks = max((end_ms - start_ms) / (7 * 24 * 3600 * 1000), 1e-9)
    mdf = simulate_money(res.trades, symbol_spec(p.symbol), money)
    mm = money_metrics(mdf, money, weeks)
    o = {
        "n": int(len(res.trades)),
        "r_total": round(float(res.trades["r"].sum()), 3) if len(res.trades) else 0.0,
        "r_per_week": round(float(res.trades["r"].sum()) / weeks, 4) if len(res.trades) else 0.0,
        "m1_coverage": round(res.m1_coverage, 3),
        "return_pct": mm["return_pct"],
        "max_dd_pct": mm["max_dd_pct"],
        "llm_stats": bundle.stats,
    }
    return o


def main():
    cache_stats()
    import_csv()
    ds = DataSet.load("XAUUSD", use_m1=True)
    print("m1 loaded", len(ds.m1) if ds.m1 else 0, "m15", len(ds.bars))

    # Window = CSV coverage clipped to available M15
    start_ms = max(int(ds.m1.ts[0]), int(pd.Timestamp("2026-01-01", tz="UTC").timestamp() * 1000))
    end_ms = int(ds.m1.ts[-1]) + 60_000
    print(
        "window",
        pd.to_datetime(start_ms, unit="ms", utc=True),
        "->",
        pd.to_datetime(end_ms, unit="ms", utc=True),
    )

    configs = [
        ("v004", {}),
        (
            "+tp1",
            {"llm.tp1": "cached", "llm.prompt_version": "v2"},
        ),
        (
            "+context",
            {"llm.context": "cached", "llm.prompt_version": "v2", "llm.use": ["day_type"]},
        ),
        (
            "+tp1+context",
            {
                "llm.tp1": "cached",
                "llm.context": "cached",
                "llm.prompt_version": "v2",
                "llm.use": ["day_type"],
            },
        ),
    ]

    rows = []
    for label, ov in configs:
        print("===", label, "M15 ===")
        a = run_one(ds, f"v004{label}" if label != "v004" else "v004", ov, start_ms, end_ms, use_m1=False)
        print(a)
        print("===", label, "M1 ===")
        b = run_one(ds, f"v004{label}" if label != "v004" else "v004", ov, start_ms, end_ms, use_m1=True)
        print(b)
        rows.append({"label": label, "m15": a, "m1": b})

    out = {
        "window": {
            "start": str(pd.to_datetime(start_ms, unit="ms", utc=True)),
            "end": str(pd.to_datetime(end_ms, unit="ms", utc=True)),
        },
        "rows": rows,
    }
    out_path = ROOT / "reports" / "backtest" / "_m1_csv_fourway_summary.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print("wrote", out_path)

    print("\n## Summary")
    print(f"窗口 {out['window']['start']} → {out['window']['end']}")
    print(f"{'配置':<16} {'M15-only':>12} {'M1回放':>12} {'差异':<40}")
    for r in rows:
        m15, m1 = r["m15"], r["m1"]
        diff = f"金额 {m1['return_pct']-m15['return_pct']:+.1f}pp；回撤 {m15['max_dd_pct']:.1f}%→{m1['max_dd_pct']:.1f}%"
        print(
            f"{r['label']:<16} {m15['return_pct']:>+11.1f}% {m1['return_pct']:>+11.1f}% {diff}"
        )


if __name__ == "__main__":
    main()
