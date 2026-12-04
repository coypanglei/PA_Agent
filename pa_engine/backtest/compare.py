"""A/B comparison of two backtests over the same period.

Primary metric: R per week, paired by calendar week (same market, two rule sets),
bootstrap CI over weeks. Secondary: expectancy per trade, independent bootstrap.
Verdict: better / worse / inconclusive; < MIN_TRADES trades on either side is
always inconclusive.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

WEEK_MS = 7 * 86_400_000
MIN_TRADES = 100


def _weekly(trades: pd.DataFrame, start_ms: int, end_ms: int) -> np.ndarray:
    n_weeks = max(1, int(np.ceil((end_ms - start_ms) / WEEK_MS)))
    out = np.zeros(n_weeks)
    if trades.empty:
        return out
    wk = ((trades["exit_ts"].to_numpy(np.int64) - start_ms) // WEEK_MS).clip(0, n_weeks - 1)
    np.add.at(out, wk, trades["r"].to_numpy(float))
    return out


def _ci(samples: np.ndarray) -> tuple[float, float]:
    return float(np.percentile(samples, 2.5)), float(np.percentile(samples, 97.5))


def compare(a: pd.DataFrame, b: pd.DataFrame, *, start_ms: int, end_ms: int, n_boot: int = 10_000, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    wa, wb = _weekly(a, start_ms, end_ms), _weekly(b, start_ms, end_ms)
    diff = wb - wa
    idx = rng.integers(0, len(diff), size=(n_boot, len(diff)))
    boot_week = diff[idx].mean(axis=1)
    lo_w, hi_w = _ci(boot_week)

    ra, rb = a["r"].to_numpy(float), b["r"].to_numpy(float)
    if len(ra) and len(rb):
        ba = ra[rng.integers(0, len(ra), size=(n_boot, len(ra)))].mean(axis=1)
        bb = rb[rng.integers(0, len(rb), size=(n_boot, len(rb)))].mean(axis=1)
        lo_e, hi_e = _ci(bb - ba)
        exp_diff = float(rb.mean() - ra.mean())
    else:
        lo_e = hi_e = exp_diff = float("nan")

    if min(len(ra), len(rb)) < MIN_TRADES:
        verdict = "inconclusive"
        why = f"fewer than {MIN_TRADES} trades on one side ({len(ra)} vs {len(rb)})"
    elif lo_w > 0:
        verdict, why = "better", "95% CI of weekly R difference is above 0"
    elif hi_w < 0:
        verdict, why = "worse", "95% CI of weekly R difference is below 0"
    else:
        verdict, why = "inconclusive", "95% CI of weekly R difference contains 0"

    sa, sb = set(a["signal_id"]) if len(a) else set(), set(b["signal_id"]) if len(b) else set()
    only_a = a[a["signal_id"].isin(sa - sb)] if len(a) else a
    only_b = b[b["signal_id"].isin(sb - sa)] if len(b) else b
    both = sa & sb
    common_a = a[a["signal_id"].isin(both)]["r"].sum() if len(a) else 0.0
    common_b = b[b["signal_id"].isin(both)]["r"].sum() if len(b) else 0.0
    return {
        "verdict": verdict,
        "why": why,
        "weeks": int(len(diff)),
        "r_per_week": {"a": round(float(wa.mean()), 4), "b": round(float(wb.mean()), 4),
                       "diff": round(float(diff.mean()), 4), "ci95": [round(lo_w, 4), round(hi_w, 4)]},
        "expectancy_r": {"a": round(float(ra.mean()), 4) if len(ra) else None,
                         "b": round(float(rb.mean()), 4) if len(rb) else None,
                         "diff": round(exp_diff, 4), "ci95": [round(lo_e, 4), round(hi_e, 4)]},
        "trades": {"a": int(len(ra)), "b": int(len(rb))},
        "attribution": {
            "common_signals": len(both),
            "common_r": {"a": round(float(common_a), 3), "b": round(float(common_b), 3)},
            "only_a": {"n": int(len(only_a)), "r": round(float(only_a["r"].sum()), 3) if len(only_a) else 0.0},
            "only_b": {"n": int(len(only_b)), "r": round(float(only_b["r"].sum()), 3) if len(only_b) else 0.0},
        },
    }


def render_compare(label_a: str, label_b: str, c: dict) -> str:
    rw, ex, at = c["r_per_week"], c["expectancy_r"], c["attribution"]
    return "\n".join(
        [
            f"# {label_b} vs {label_a}: **{c['verdict']}**",
            f"{c['why']}. {c['weeks']} weeks, trades {c['trades']['a']} -> {c['trades']['b']}.",
            "",
            "| metric | A | B | B-A | 95% CI |",
            "|---|---|---|---|---|",
            f"| R / week | {rw['a']} | {rw['b']} | {rw['diff']} | {rw['ci95']} |",
            f"| expectancy R / trade | {ex['a']} | {ex['b']} | {ex['diff']} | {ex['ci95']} |",
            "",
            f"Where the difference comes from: {at['common_signals']} common signals "
            f"(R {at['common_r']['a']} -> {at['common_r']['b']}); only in A: {at['only_a']['n']} trades, "
            f"R {at['only_a']['r']}; only in B: {at['only_b']['n']} trades, R {at['only_b']['r']}.",
            "",
        ]
    )
