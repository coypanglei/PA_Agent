"""Expectancy per quantile bucket of every signal-time indicator (train only by default).

Shows which indicators separate winning from losing signals, so a filter is
chosen from evidence and then confirmed with eng_compare on validate.

    python tools/eng_buckets.py --params v001                       # raw signal population
    python tools/eng_buckets.py --params v001 --keep-risk           # with the risk guard on
    python tools/eng_buckets.py --params v001 --by setup --q 4
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.api import DataSet, backtest  # noqa: E402
from pa_engine.backtest.registry import REPORTS_DIR  # noqa: E402
from pa_engine.config import apply_cli_overrides, load_params, with_overrides  # noqa: E402

NO_RISK_LIMITS = {"risk.max_concurrent": 99, "risk.max_total_risk_pct": 999.0, "risk.max_daily_loss_pct": 999.0,
                  "risk.max_consecutive_losses": 999}


def add_derived(df: pd.DataFrame, tz_hours: float) -> pd.DataFrame:
    """Side-relative versions of directional indicators (+ = with the trade)."""
    s = df["side"].astype(float)
    df["rel_ema_slope_atr"] = s * df["f_ema_slope_atr"]
    df["rel_above_ema_frac"] = np.where(s > 0, df["f_above_ema_frac"], 1 - df["f_above_ema_frac"])
    df["rel_close_pos"] = np.where(s > 0, df["f_close_pos"], 1 - df["f_close_pos"])
    df["rel_always_in"] = s * df["f_always_in"]
    df["stop_atr"] = (df["entry"] - df["init_sl"]).abs() / df["f_atr"]
    df["hour_local"] = ((df["signal_ts"] // 3_600_000 + tz_hours) % 24).astype(int)
    df["side_name"] = np.where(s > 0, "long", "short")
    return df


def bucket_table(df: pd.DataFrame, col: str, q: int) -> pd.DataFrame:
    x = df[col]
    if x.nunique() <= 8:
        keys = x
    else:
        keys = pd.qcut(x.rank(method="first"), q, labels=False)
        edges = df.groupby(keys)[col].agg(["min", "max"])
    g = df.groupby(keys)["r"]
    out = pd.DataFrame({"n": g.size(), "exp_r": g.mean().round(4), "win": (df["r"] > 0).groupby(keys).mean().round(3),
                        "total_r": g.sum().round(1)})
    if x.nunique() > 8:
        out.index = [f"{edges.loc[k, 'min']:.3g}..{edges.loc[k, 'max']:.3g}" for k in out.index]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v001")
    ap.add_argument("--period", default="train")
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--keep-risk", action="store_true", help="keep the risk guard (default: off, raw signals)")
    ap.add_argument("--by", default=None, help="split every table by this column too (e.g. setup)")
    ap.add_argument("--q", type=int, default=5)
    args = ap.parse_args()
    p = apply_cli_overrides(load_params(args.params), args.set)
    if not args.keep_risk:
        p = with_overrides(p, NO_RISK_LIMITS).model_copy(update={"version": p.version})
    ds = DataSet.load(p.symbol)
    res, _, _ = backtest(ds, p, args.period, save=False)
    df = add_derived(res.trades.copy(), p.session.tz_offset_hours)
    cols = ["setup", "side_name", "regime", "hour_local", "stop_atr"] + \
        [c for c in df.columns if c.startswith(("f_", "rel_")) and c not in ("f_always_in", "f_ema_slope_atr", "f_close_pos", "f_above_ema_frac")]
    lines = [f"# Buckets {p.version} {args.period} ({'risk guard on' if args.keep_risk else 'raw signals'})", "",
             f"n={len(df)} exp={df['r'].mean():.4f} total={df['r'].sum():.1f}R", ""]
    groups = [("all", df)] if not args.by else [(f"{args.by}={k}", g) for k, g in df.groupby(args.by)]
    for label, sub in groups:
        if args.by:
            lines += [f"## {label} (n={len(sub)} exp={sub['r'].mean():.4f})", ""]
        for col in cols:
            if col == args.by or sub[col].nunique() < 2:
                continue
            t = bucket_table(sub, col, args.q)
            lines += [f"### {col}", "", t.to_markdown(), ""]
    text = "\n".join(lines)
    out = REPORTS_DIR / f"buckets_{p.version.replace('+', '_')[:60]}_{args.period}{'_' + args.by if args.by else ''}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print("saved:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
