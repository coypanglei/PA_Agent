"""Study for v059: same-side stacking caps and wide-stop / min-lot trades.

    python tools/_tmp_study_stack_widestop.py

Same-side caps are a monkeypatch on Engine._admit for this process only.
Period 2009-01-01..2025-12-31 (holdout 2026 is not touched).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pa_engine.engine.core as core  # noqa: E402
from pa_engine.backtest.api import DataSet, backtest, money_config, symbol_spec  # noqa: E402
from pa_engine.backtest.money import money_metrics, simulate_money  # noqa: E402
from pa_engine.backtest.registry import REPORTS_DIR  # noqa: E402
from pa_engine.config import load_params, with_overrides  # noqa: E402

PARAMS = "v059_shorts_sg"
PERIOD = "2009-01-01..2025-12-31"
EQUITY = 4000.0
CUTS = {"pre2021": ("2009-01-01", "2021-01-01"), "train21-23": ("2021-01-01", "2024-01-01"),
        "valid24-25": ("2024-01-01", "2026-01-01")}

CAP = {"same_side": 0, "same_zone": 0}
_orig_admit = core.Engine._admit


def _admit(self, sig):
    if not _orig_admit(self, sig):
        return False
    open_sigs = list(self.broker.pending()) + [p.signal for p in self.broker.positions()]
    if CAP["same_side"] > 0 and sum(1 for s in open_sigs if s.side == sig.side) >= CAP["same_side"]:
        self.log.add("blocked", id=sig.id, setup=sig.setup, reason="max_same_side")
        return False
    if CAP["same_zone"] > 0 and sum(1 for s in open_sigs if s.side == sig.side and s.zone_id == sig.zone_id) >= CAP["same_zone"]:
        self.log.add("blocked", id=sig.id, setup=sig.setup, reason="max_same_zone")
        return False
    return True


core.Engine._admit = _admit


def ms(day: str) -> int:
    return int(pd.Timestamp(day, tz="UTC").timestamp() * 1000)


def r_stats(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"n": 0}
    r = df.sort_values("exit_ts")["r"].to_numpy(float)
    eq = np.concatenate(([0.0], np.cumsum(r)))
    dd = float((np.maximum.accumulate(eq) - eq).max())
    w, l = r[r > 0], r[r < 0]
    return {"n": len(r), "win": round(float((r > 0).mean()), 3), "exp": round(float(r.mean()), 3),
            "total_r": round(float(r.sum()), 1), "pf": round(float(w.sum() / -l.sum()), 2) if l.sum() < 0 else None,
            "max_dd_r": round(dd, 1)}


def stack_depth(df: pd.DataFrame) -> np.ndarray:
    """Same-side trades already open at each trade's entry."""
    e, x, s = df["entry_ts"].to_numpy(), df["exit_ts"].to_numpy(), df["side"].to_numpy()
    out = np.zeros(len(df), dtype=int)
    for k in range(len(df)):
        out[k] = int(((s == s[k]) & (e < e[k]) & (x > e[k])).sum())
    return out


def clusters(df: pd.DataFrame) -> pd.DataFrame:
    """Chains of overlapping same-side trades."""
    rows = []
    for side, g in df.sort_values("entry_ts").groupby("side"):
        cur, end = [], -1
        for t in g.itertuples(index=False):
            if cur and t.entry_ts >= end:
                rows.append((side, len(cur), sum(c.r for c in cur), cur[0].entry_ts))
                cur, end = [], -1
            cur.append(t)
            end = max(end, t.exit_ts)
        if cur:
            rows.append((side, len(cur), sum(c.r for c in cur), cur[0].entry_ts))
    return pd.DataFrame(rows, columns=["side", "size", "r", "start_ts"])


COMPOUND = "--fixed" not in sys.argv


def run(ds: DataSet, label: str, overrides: dict, same_side: int = 0, same_zone: int = 0):
    CAP["same_side"], CAP["same_zone"] = same_side, same_zone
    p = load_params(PARAMS)
    if overrides:
        p = with_overrides(p, overrides).model_copy(update={"version": p.version})
    cfg = money_config(p, equity=EQUITY)
    cfg.compound = COMPOUND
    t0 = time.perf_counter()
    res, _, _ = backtest(ds, p, PERIOD, save=False, money=cfg)
    m = simulate_money(res.trades, symbol_spec(p.symbol), cfg)
    taken = m[m["skipped"] == ""].copy()
    mm = money_metrics(m, cfg, 1.0)
    row = {"variant": label, **r_stats(taken), "ret%": mm["return_pct"], "dd%": mm["max_dd_pct"],
           "split%": round(float((taken["partial_lots"] > 0).mean()) * 100, 1),
           "risk>1.2%": int((taken["risk_pct_actual"] > 1.2).sum())}
    for name, (a, b) in CUTS.items():
        sub = taken[(taken["entry_ts"] >= ms(a)) & (taken["entry_ts"] < ms(b))]
        st = r_stats(sub)
        row[f"{name} R/dd"] = f"{st.get('total_r', 0)}/{st.get('max_dd_r', 0)} (n={st['n']})"
    print(f"  {label}: {time.perf_counter() - t0:.0f}s", flush=True)
    return row, taken


def table(rows: list[dict]) -> str:
    return pd.DataFrame(rows).to_markdown(index=False)


def bucket(df: pd.DataFrame, key: pd.Series, name: str) -> str:
    rows = []
    for k, g in df.groupby(key, observed=True):
        st = r_stats(g)
        rows.append({name: k, **st, "pnl$": round(float(g["pnl"].sum()), 0),
                     "avg_risk%": round(float(g["risk_pct_actual"].mean()), 2)})
    return pd.DataFrame(rows).to_markdown(index=False)


def main() -> int:
    ds = DataSet.load("XAUUSD")
    print("data loaded", flush=True)
    variants = [
        ("base v059", {}, 0, 0),
        ("same_side<=2", {}, 2, 0),
        ("same_side<=1", {}, 1, 0),
        ("same_zone<=1", {}, 0, 1),
        ("overshoot 1.5", {"risk.max_risk_overshoot_ratio": 1.5}, 0, 0),
        ("overshoot 1.25", {"risk.max_risk_overshoot_ratio": 1.25}, 0, 0),
        ("no wide-stop module", {"big_cycle.downtrend_wide_long": False}, 0, 0),
    ]
    if not COMPOUND:
        variants = [v for v in variants if v[0] in ("base v059", "overshoot 1.5", "overshoot 1.25", "no wide-stop module")]
        variants.append(("overshoot 1.0 (no min-lot bump)", {"risk.max_risk_overshoot_ratio": 1.0}, 0, 0))
    rows, base = [], None
    for label, ov, ss, sz in variants:
        row, taken = run(ds, label, ov, ss, sz)
        rows.append(row)
        if base is None:
            base = taken

    b = base.copy()
    b["stop_atr"] = (b["entry"] - b["init_sl"]).abs() / b["f_atr"]
    b["stop_bin"] = pd.cut(b["stop_atr"], [0, 2.5, 3.05, 4.5, 99], labels=["<=2.5", "2.5-3", "3-4.5", ">4.5"])
    b["split"] = np.where(b["partial_lots"] > 0, "split", "no_split")
    b["overshoot"] = np.where(b["risk_pct_actual"] > 1.2, "risk>1.2%", "risk<=1.2%")
    b["side_name"] = np.where(b["side"] > 0, "long", "short")
    b["depth"] = stack_depth(b)
    cl = clusters(b)

    lines = [f"# Study {PARAMS} {PERIOD} (equity {EQUITY:.0f}, {'compound' if COMPOUND else 'fixed'})", "",
             "## Variants", "", table(rows), "",
             "## Base: by stop distance (ATR)", "", bucket(b, b["stop_bin"], "stop_atr"), "",
             "## Base: by stop distance x side", "", bucket(b, b["stop_bin"].astype(str) + " " + b["side_name"], "bin_side"), "",
             "## Base: split vs no split", "", bucket(b, b["split"], "split"), "",
             "## Base: actual risk", "", bucket(b, b["overshoot"], "risk"), "",
             "## Base: same-side trades already open at entry", "", bucket(b, b["depth"], "depth"), "",
             "## Base: same-side clusters", "",
             cl.groupby("size")["r"].agg(n="size", mean_r="mean", total_r="sum", worst="min").round(2).to_markdown(), "",
             "### Worst clusters", "",
             cl.nsmallest(8, "r").assign(start=lambda d: pd.to_datetime(d["start_ts"], unit="ms").dt.strftime("%Y-%m-%d %H:%M"))
             [["start", "side", "size", "r"]].round(2).to_markdown(index=False), ""]
    text = "\n".join(lines)
    out = REPORTS_DIR / f"study_stack_widestop_{PARAMS}{'' if COMPOUND else '_fixed'}_{time.strftime('%Y%m%d-%H%M%S')}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print("saved:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
