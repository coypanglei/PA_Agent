"""One-parameter sweep or ablation; each variant is compared with the base on train AND validate.

    python tools/eng_sweep.py --params v001 --param exits.tp1_r --values 0.8 1 1.5 2
    python tools/eng_sweep.py --params v001 --ablation
    python tools/eng_sweep.py --params v001 --periods train --variant "setups.min_stop_atr=1.0" --variant "..."
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.backtest.api import DataSet, backtest  # noqa: E402
from pa_engine.backtest.compare import compare  # noqa: E402
from pa_engine.backtest.registry import REPORTS_DIR, period_bounds  # noqa: E402
from pa_engine.config import load_params, parse_overrides, with_overrides  # noqa: E402

ABLATIONS: list[dict] = [
    {"setups.trend_pullback.enabled": False},
    {"setups.range_fade.enabled": False},
    {"setups.failed_breakout.enabled": False},
    {"setups.breakout_retest.enabled": False},
    {"setups.trend_pullback.require_ema_touch": False},
    {"setups.trend_pullback.regimes": []},
    {"setups.range_fade.regimes": []},
    {"setups.failed_breakout.regimes": []},
    {"setups.breakout_retest.regimes": []},
    {"exits.trail": "none"},
    {"exits.be_after_tp1": False},
    {"exits.tp1_frac": 0.0},
    {"session.flat_at": None, "session.entry_start": "00:00", "session.entry_end": "23:59"},
    {"risk.max_concurrent": 1},
]


def _variants(args) -> list[dict]:
    if args.ablation:
        return ABLATIONS
    if args.variant:
        return [parse_overrides(v.split(";")) for v in args.variant]
    values = []
    for raw in args.values:
        try:
            values.append(json.loads(raw))
        except json.JSONDecodeError:
            values.append(raw)
    return [{args.param: v} for v in values]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v001")
    ap.add_argument("--param")
    ap.add_argument("--values", nargs="*", default=[])
    ap.add_argument("--ablation", action="store_true")
    ap.add_argument("--variant", action="append", default=[],
                    help='one variant per flag, keys joined by ";", e.g. "setups.min_stop_atr=1.0;session.entry_end=15:00"')
    ap.add_argument("--periods", nargs="+", default=["train", "validate"])
    args = ap.parse_args()
    base = load_params(args.params)
    ds = DataSet.load(base.symbol)
    base_runs = {per: backtest(ds, base, per, save=False)[0] for per in args.periods}
    rows = []
    for ov in _variants(args):
        label = ",".join(f"{k}={v}" for k, v in ov.items())
        p = with_overrides(base, ov).model_copy(update={"version": f"{base.version}+{label}"})
        row = {"variant": label}
        for per in args.periods:
            res = backtest(ds, p, per, save=False)[0]
            a, b = period_bounds(per)
            c = compare(base_runs[per].trades, res.trades, start_ms=a, end_ms=b, n_boot=4000)
            row[per] = {"n": c["trades"]["b"], "exp": c["expectancy_r"]["b"], "r_wk": c["r_per_week"]["b"],
                        "d_r_wk": c["r_per_week"]["diff"], "ci": c["r_per_week"]["ci95"], "verdict": c["verdict"]}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))
    base_row = {per: {"n": len(r.trades), "exp": round(float(r.trades["r"].mean()), 4) if len(r.trades) else None}
                for per, r in base_runs.items()}
    out = REPORTS_DIR / f"sweep_{time.strftime('%Y%m%d-%H%M%S')}_{base.version}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "sweep.json").write_text(json.dumps({"base": base.version, "base_runs": base_row, "rows": rows}, indent=2), encoding="utf-8")
    lines = [f"# Sweep vs {base.version}", "", f"base: {json.dumps(base_row)}", "",
             "| variant | " + " | ".join(f"{p} n / exp / R/wk / dR/wk [CI] / verdict" for p in args.periods) + " |",
             "|---|" + "---|" * len(args.periods)]
    for r in rows:
        cells = [f"{r[p]['n']} / {r[p]['exp']} / {r[p]['r_wk']} / {r[p]['d_r_wk']} {r[p]['ci']} / {r[p]['verdict']}" for p in args.periods]
        lines.append(f"| {r['variant']} | " + " | ".join(cells) + " |")
    (out / "sweep.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("saved:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
