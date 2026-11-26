"""Export PA two-stage decisions for KhQuant replay (15m frame, DuckDB 5m source).

Resamples KhQuant DuckDB 5m bars to 15m, walks decision times, runs PA orchestrator
(chained continuity optional), writes CSV for strategies/【PA】*_5m回放.py.

Example::

    python tools/export_kh_signals.py ^
      --symbol 159607 --code 159607.SZ ^
      --start 20250211 --end 20260429 ^
      --cadence daily --chained ^
      --duckdata D:/duckdata ^
      --out "..\\CSkhQuant-main\\CSkhQuant-main\\strategies\\data\\pa_signals_159607.csv"
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KH_ROOT = ROOT.parent.parent / "CSkhQuant-main" / "CSkhQuant-main"
if KH_ROOT.is_dir() and str(KH_ROOT) not in sys.path:
    sys.path.insert(0, str(KH_ROOT))

from pa_agent.ai.deepseek_client import DeepSeekClient  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.config.paths import EXPERIENCE_DIR, PROMPT_DIR, SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings, provider_api_key_configured  # noqa: E402
from pa_agent.data.base import KlineBar  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.util.event_bus import EventBus  # noqa: E402
from pa_agent.util.threading import CancelToken  # noqa: E402

from duckdb_storage.stock_db import StockDB  # noqa: E402

CSV_FIELDS = [
    "signal_time",
    "symbol",
    "timeframe",
    "order_type",
    "order_direction",
    "entry_price",
    "stop_loss_price",
    "take_profit_price",
    "model",
    "terminal_outcome",
]


def _ensure_qt_app() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return
    if QApplication.instance() is None:
        QApplication([])


def _load_5m(duckdata: str, code: str, start: str, end: str) -> pd.DataFrame:
    db = StockDB(code, duckdata, read_only=True)
    try:
        df = db.get_kline("5m", start_time=start, end_time=end)
    finally:
        db.close()
    if df.empty:
        return df
    df = df.copy()
    df["time"] = pd.to_datetime(df["time"])
    return df.sort_values("time").reset_index(drop=True)


def _resample_15m(df5: pd.DataFrame) -> pd.DataFrame:
    if df5.empty:
        return df5
    x = df5.set_index("time")
    agg = {
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }
    if "amount" in x.columns:
        agg["amount"] = "sum"
    r = x.resample("15min", label="right", closed="right").agg(agg)
    r = r.dropna(subset=["open", "high", "low", "close"])
    return r.reset_index()


def _bars_to_kline(bars_asc: list[KlineBar]) -> list[KlineBar]:
    """Re-seq newest-first list for build_analysis_frame."""
    n = len(bars_asc)
    out: list[KlineBar] = []
    for i, b in enumerate(reversed(bars_asc)):
        seq = i + 1
        out.append(
            KlineBar(
                seq=seq,
                ts_open=b.ts_open,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                amount=getattr(b, "amount", 0.0),
                pct_chg=getattr(b, "pct_chg", None),
                closed=True,
            )
        )
    return out


def _df_to_bars(df15: pd.DataFrame, upto_idx: int) -> list[KlineBar]:
    slice_df = df15.iloc[: upto_idx + 1]
    bars: list[KlineBar] = []
    for i, row in slice_df.iterrows():
        ts = pd.Timestamp(row["time"])
        ms = int(ts.timestamp() * 1000)
        bars.append(
            KlineBar(
                seq=0,
                ts_open=ms,
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row.get("volume", 0) or 0),
                amount=float(row.get("amount", 0) or 0),
                closed=True,
            )
        )
    return bars


def _decision_indices(df15: pd.DataFrame, start: str, end: str, cadence: str) -> list[int]:
    t0 = pd.Timestamp(start)
    t1 = pd.Timestamp(end) + pd.Timedelta(hours=23, minutes=59)
    mask = (df15["time"] >= t0) & (df15["time"] <= t1)
    sub = df15.loc[mask]
    if sub.empty:
        return []
    if cadence == "15m":
        return sub.index.tolist()
    # daily: last 15m bar per session date
    idxs: list[int] = []
    for _, grp in sub.groupby(sub["time"].dt.date):
        idxs.append(int(grp.index[-1]))
    return idxs


def _load_done_times(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    done: set[str] = set()
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("signal_time"):
                done.add(row["signal_time"])
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbol", default="159607")
    ap.add_argument("--code", default="159607.SZ")
    ap.add_argument("--timeframe", default="15m")
    ap.add_argument("--start", default="20250211")
    ap.add_argument("--end", default="20260429")
    ap.add_argument("--cadence", choices=("15m", "daily"), default="daily")
    ap.add_argument("--duckdata", default=r"D:\duckdata")
    ap.add_argument("--warmup-start", default="20241101", help="5m download from (for 100x15m warmup)")
    ap.add_argument("--bars", type=int, default=100)
    ap.add_argument("--chained", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="max new LLM steps (0=all)")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument(
        "--tradable-only",
        action="store_true",
        help="omit 不下单 rows from CSV (default: one row per decision day)",
    )
    ap.add_argument("--out", type=str, default="")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    _ensure_qt_app()

    settings = load_settings(SETTINGS_JSON_PATH)
    env_key = (os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY") or "").strip()
    if env_key and not (settings.provider.api_key or "").strip():
        settings.provider.api_key = env_key
    from pa_agent.ai.cursor_connector import sync_cursor_provider_on_load  # noqa: E402
    from pa_agent.ai.qclaw_connector import sync_qclaw_agent_provider_on_load  # noqa: E402
    from pa_agent.ai.qoder_connector import sync_qoder_cn_provider_on_load  # noqa: E402
    from pa_agent.ai.trae_connector import sync_trae_cn_provider_on_load  # noqa: E402
    from pa_agent.ai.workbuddy_connector import sync_workbuddy_provider_on_load  # noqa: E402

    sync_qclaw_agent_provider_on_load(settings, save_path=SETTINGS_JSON_PATH)
    sync_workbuddy_provider_on_load(settings, save_path=SETTINGS_JSON_PATH)
    sync_cursor_provider_on_load(settings, save_path=SETTINGS_JSON_PATH)
    sync_trae_cn_provider_on_load(settings, save_path=SETTINGS_JSON_PATH)
    sync_qoder_cn_provider_on_load(settings, save_path=SETTINGS_JSON_PATH)
    if not provider_api_key_configured(settings):
        logging.error(
            "No API key: set provider.api_key in config/settings.json "
            "or run with WorkBuddy / CodeBuddy logged in"
        )
        return 2

    out_path = Path(args.out) if args.out else (
        KH_ROOT / "strategies" / "data" / f"pa_signals_{args.symbol}.csv"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    df5 = _load_5m(args.duckdata, args.code, args.warmup_start, args.end)
    if df5.empty:
        logging.error("No 5m data for %s in %s", args.code, args.duckdata)
        return 1
    df15 = _resample_15m(df5)
    indices = _decision_indices(df15, args.start, args.end, args.cadence)
    if not indices:
        logging.error("No 15m decision points in range")
        return 1

    done = _load_done_times(out_path) if args.resume else set()
    write_header = not out_path.exists() or out_path.stat().st_size == 0
    exp = ExperienceReader(experience_dir=EXPERIENCE_DIR)
    asm = PromptAssembler(
        prompt_dir=PROMPT_DIR,
        experience_reader=exp,
        prompt_settings=settings.prompt,
    )
    validator = JsonValidator()
    client = DeepSeekClient(settings=settings.provider)
    bus = EventBus()

    prev_record = None
    if args.resume and done:
        logging.info("Resume: skip %d existing rows", len(done))

    new_count = 0
    with out_path.open("a", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()

        with tempfile.TemporaryDirectory(prefix="pa_kh_export_") as tmp:
            orch = TwoStageOrchestrator(
                client=client,
                assembler=asm,
                router=route_strategy_files,
                validator=validator,
                pending_writer=PendingWriter(
                    pending_dir=Path(tmp), event_bus=bus, api_key=settings.provider.api_key
                ),
                exp_reader=exp,
                settings=settings,
            )
            cancel = CancelToken()

            total = len(indices)
            for step_i, idx in enumerate(indices, start=1):
                sig_time = pd.Timestamp(df15.loc[idx, "time"])
                sig_str = sig_time.strftime("%Y-%m-%d %H:%M:%S")
                already = sig_str in done
                if already and not args.chained:
                    continue
                if args.limit and new_count >= args.limit:
                    break

                pos = df15.index.get_loc(idx)
                if isinstance(pos, slice):
                    pos = pos.stop - 1
                if pos + 1 < args.bars:
                    logging.warning("skip %s: insufficient 15m history", sig_str)
                    continue

                bars_asc = _df_to_bars(df15, pos)
                bars_nf = _bars_to_kline(bars_asc[-args.bars :])
                frame = build_analysis_frame(bars_nf, args.bars, args.symbol, args.timeframe)
                if frame is None:
                    logging.warning("skip %s: frame build failed", sig_str)
                    continue

                if already and args.chained:
                    logging.info(
                        "resume chain replay (%d/%d) @ %s",
                        step_i,
                        total,
                        sig_str,
                    )

                t0 = time.perf_counter()
                try:
                    record = orch.submit(
                        frame=frame,
                        cancel_token=cancel,
                        on_event=lambda _e: None,
                        previous_record=prev_record if args.chained else None,
                    )
                except Exception as exc:  # noqa: BLE001
                    logging.error("LLM failed @ %s: %s", sig_str, exc)
                    continue
                elapsed = time.perf_counter() - t0
                if args.chained:
                    prev_record = record

                if already:
                    continue

                exc = getattr(record, "exception", None) or {}
                if exc.get("type"):
                    logging.error("skip %s: pipeline error %s", sig_str, exc.get("type"))
                    continue
                dec = (record.stage2_decision or {}).get("decision") or {}
                ot = str(dec.get("order_type") or "不下单")
                if args.tradable_only and ot in ("不下单", "no_order", ""):
                    logging.info("skip write %s: 不下单 (tradable-only)", sig_str)
                    done.add(sig_str)
                    continue
                row = {
                    "signal_time": sig_str,
                    "symbol": args.symbol,
                    "timeframe": args.timeframe,
                    "order_type": ot if ot else "不下单",
                    "order_direction": str(dec.get("order_direction") or ""),
                    "entry_price": dec.get("entry_price", ""),
                    "stop_loss_price": dec.get("stop_loss_price", ""),
                    "take_profit_price": dec.get("take_profit_price", ""),
                    "model": getattr(settings.provider, "model", ""),
                    "terminal_outcome": str(
                        dec.get("terminal_outcome")
                        or (record.stage2_decision or {}).get("terminal_outcome")
                        or ""
                    ),
                }
                writer.writerow(row)
                f.flush()
                done.add(sig_str)
                new_count += 1
                logging.info(
                    "[%d/%d] %s  %s %s  %.1fs",
                    step_i,
                    total,
                    sig_str,
                    row["order_direction"],
                    row["order_type"],
                    elapsed,
                )

    logging.info("Wrote/append %d rows -> %s", new_count, out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
