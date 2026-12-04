"""Fixed train / validate / holdout split and the append-only run registry."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import time
from pathlib import Path

import pandas as pd

from pa_engine.config import ROOT, Params

REPORTS_DIR = ROOT / "reports" / "backtest"
REGISTRY = REPORTS_DIR / "registry.jsonl"
SPLIT_FILE = ROOT / "config" / "engine" / "splits.json"


def _month_start(ms: int, months_back: int) -> int:
    d = dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
    y, m = d.year, d.month - months_back
    while m <= 0:
        y, m = y - 1, m + 12
    return int(dt.datetime(y, m, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)


def make_splits(dense_start_ms: int, last_ms: int, *, validate_months: int = 4, holdout_months: int = 2) -> dict:
    holdout_start = _month_start(last_ms, holdout_months - 1)
    validate_start = _month_start(holdout_start, validate_months)
    return {
        "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "train": [dense_start_ms, validate_start],
        "validate": [validate_start, holdout_start],
        "holdout": [holdout_start, last_ms + 1],
        "holdout_runs": [],
    }


def load_splits() -> dict:
    if not SPLIT_FILE.exists():
        raise FileNotFoundError("config/engine/splits.json missing: run tools/eng_fetch_history.py first")
    return json.loads(SPLIT_FILE.read_text(encoding="utf-8"))


def save_splits(splits: dict) -> None:
    SPLIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    SPLIT_FILE.write_text(json.dumps(splits, indent=2), encoding="utf-8")


def period_bounds(name: str) -> tuple[int, int]:
    splits = load_splits()
    if name == "all":
        return splits["train"][0], splits["holdout"][0]
    if name not in ("train", "validate", "holdout"):
        a, b = name.split("..")
        to_ms = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp() * 1000)
        return to_ms(a), to_ms(b)
    a, b = splits[name]
    return int(a), int(b)


def git_state() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "pa_engine", "config/engine"], cwd=ROOT,
                                    capture_output=True, text=True).stdout.strip())
        return {"commit": commit, "dirty": dirty}
    except OSError:
        return {"commit": None, "dirty": None}


def runs_on_period(period: str) -> int:
    if not REGISTRY.exists():
        return 0
    n = 0
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        try:
            n += json.loads(line).get("period") == period
        except json.JSONDecodeError:
            continue
    return n


def register(run_id: str, params: Params, period: str, summary: dict, llm_mode: str) -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    o = summary["overall"]
    row = {
        "run_id": run_id,
        "ts": int(time.time()),
        "params_version": params.version,
        "params_sha": params.sha(),
        "period": period,
        "n": o["n"],
        "expectancy_r": o["expectancy_r"],
        "r_per_week": o["r_per_week"],
        "max_dd_r": o["max_dd_r"],
        "llm": llm_mode,
        **git_state(),
    }
    with REGISTRY.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    if period == "holdout":
        splits = load_splits()
        splits["holdout_runs"].append({"run_id": run_id, "params_version": params.version})
        save_splits(splits)


def new_run_id(params: Params, period: str) -> str:
    return f"{time.strftime('%Y%m%d-%H%M%S')}_{params.version}_{period.replace('..', '_')}"


def run_dir(run_id: str) -> Path:
    return REPORTS_DIR / run_id
