"""Metrics, grouped breakdowns and the markdown report for one backtest."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from pa_engine.backtest.runner import BacktestResult

WEEK_MS = 7 * 86_400_000


def _iso(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


def core_metrics(r: np.ndarray, weeks: float) -> dict:
    n = int(len(r))
    if n == 0:
        return {"n": 0, "win_rate": None, "expectancy_r": None, "total_r": 0.0, "pf": None,
                "max_dd_r": 0.0, "r_per_week": 0.0, "trades_per_week": 0.0}
    wins, losses = r[r > 0], r[r < 0]
    equity = np.concatenate(([0.0], np.cumsum(r)))
    dd = np.maximum.accumulate(equity) - equity
    return {
        "n": n,
        "win_rate": round(float((r > 0).mean()), 4),
        "expectancy_r": round(float(r.mean()), 4),
        "total_r": round(float(r.sum()), 3),
        "pf": round(float(wins.sum() / -losses.sum()), 3) if len(losses) and losses.sum() < 0 else None,
        "avg_win_r": round(float(wins.mean()), 3) if len(wins) else None,
        "avg_loss_r": round(float(losses.mean()), 3) if len(losses) else None,
        "max_dd_r": round(float(dd.max()), 3),
        "r_per_week": round(float(r.sum() / weeks), 4) if weeks > 0 else None,
        "trades_per_week": round(n / weeks, 3) if weeks > 0 else None,
    }


def _session(ts_ms: int) -> str:
    h = dt.datetime.fromtimestamp(ts_ms / 1000, dt.timezone.utc).hour
    if 0 <= h < 7:
        return "asia"
    if 7 <= h < 13:
        return "london"
    if 13 <= h < 21:
        return "newyork"
    return "late"


def breakdown(trades: pd.DataFrame, key: str, weeks: float) -> list[dict]:
    if trades.empty:
        return []
    out = []
    for val, g in trades.groupby(key):
        m = core_metrics(g["r"].to_numpy(float), weeks)
        out.append({key: val, **{k: m[k] for k in ("n", "win_rate", "expectancy_r", "total_r", "pf")}})
    return sorted(out, key=lambda d: -d["n"])


def summarize(res: BacktestResult) -> dict:
    t = res.trades.copy()
    weeks = max((res.end_ms - res.start_ms) / WEEK_MS, 1e-9)
    if not t.empty:
        t["session"] = [_session(int(x)) for x in t["entry_ts"]]
        t["side_name"] = np.where(t["side"] > 0, "long", "short")
    return {
        "params_version": res.params.version,
        "params_sha": res.params.sha(),
        "period": {"start": _iso(res.start_ms), "end": _iso(res.end_ms), "weeks": round(weeks, 2), "bars": res.bars},
        "overall": core_metrics(t["r"].to_numpy(float) if not t.empty else np.array([]), weeks),
        "funnel": {
            "placed": res.placed,
            "filled": int(len(t)),
            "cancelled": dict(res.cancelled),
            "blocked": dict(res.blocked),
            "vetoed": dict(res.vetoed),
        },
        "by_setup": breakdown(t, "setup", weeks),
        "by_regime": breakdown(t, "regime", weeks),
        "by_side": breakdown(t, "side_name", weeks) if not t.empty else [],
        "by_session": breakdown(t, "session", weeks) if not t.empty else [],
        "by_exit": breakdown(t, "exit_reason", weeks),
        "mae_mfe": {
            "mae_r_median": round(float(t["mae_r"].median()), 3) if not t.empty else None,
            "mfe_r_median": round(float(t["mfe_r"].median()), 3) if not t.empty else None,
            "mfe_ge_1r_frac": round(float((t["mfe_r"] >= 1).mean()), 3) if not t.empty else None,
        },
        "regime_share_of_bars": res.regime_share,
        "m1_coverage": round(res.m1_coverage, 3),
        "runtime_s": round(res.seconds, 2),
    }


def _table(rows: list[dict]) -> str:
    if not rows:
        return "_none_\n"
    keys = list(rows[0].keys())
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    for r in rows:
        lines.append("| " + " | ".join("" if r[k] is None else str(r[k]) for k in keys) + " |")
    return "\n".join(lines) + "\n"


def render_markdown(s: dict) -> str:
    o = s["overall"]
    parts = [
        f"# Backtest {s['params_version']} ({s['params_sha']})\n",
        f"Period {s['period']['start']} .. {s['period']['end']} ({s['period']['weeks']} weeks, {s['period']['bars']} bars). "
        f"M1 intrabar coverage {s['m1_coverage']:.0%}. Runtime {s['runtime_s']}s.\n",
        "## Overall\n",
        _table([o]),
        "## Funnel\n",
        "```\n" + json.dumps(s["funnel"], indent=2) + "\n```\n",
    ]
    for key, title in (("by_setup", "Setup"), ("by_regime", "Regime"), ("by_side", "Side"),
                       ("by_session", "Session (entry, UTC)"), ("by_exit", "Exit reason")):
        parts += [f"## By {title}\n", _table(s[key])]
    parts += ["## MAE / MFE\n", _table([s["mae_mfe"]])]
    parts += ["## Regime share of bars\n", _table([s["regime_share_of_bars"]])]
    return "\n".join(parts)


def save_report(res: BacktestResult, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    s = summarize(res)
    res.trades.to_parquet(out_dir / "trades.parquet", index=False)
    (out_dir / "summary.json").write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "params.json").write_text(res.params.model_dump_json(indent=2), encoding="utf-8")
    (out_dir / "report.md").write_text(render_markdown(s), encoding="utf-8")
    return s
