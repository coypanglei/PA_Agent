"""Explain max DD for the allyears v004 M1 run."""
from __future__ import annotations

import numpy as np
import pandas as pd

RUN = "reports/backtest/20261205-131052_v004_2020-12-31_2026-11-25"
TZ = 8

m = pd.read_csv(f"{RUN}/trades_money.csv")
m = m[m["skipped"].fillna("") == ""].copy()
m["exit_ts"] = m["exit_ts"].astype(np.int64)
m = m.sort_values("exit_ts")
m["exit_bj"] = pd.to_datetime(m["exit_ts"] + TZ * 3_600_000, unit="ms", utc=True)
m["entry_bj"] = pd.to_datetime(m["entry_ts"].astype(np.int64) + TZ * 3_600_000, unit="ms", utc=True)
m["year"] = m["exit_bj"].dt.year
m["month"] = m["exit_bj"].dt.to_period("M").astype(str)

eq = 2700.0 + m["pnl"].cumsum()
peak = eq.cummax()
dd = peak - eq
dd_pct = dd / peak.replace(0, np.nan) * 100
i = int(dd.idxmax()) if len(dd) else 0
# idxmax on series with original index
i_pos = int(np.argmax(dd.to_numpy()))
row = m.iloc[i_pos]
peak_before = float(peak.iloc[i_pos])
eq_at = float(eq.iloc[i_pos])

# Find peak trade index before trough
peak_pos = int(np.argmax(peak.to_numpy()[: i_pos + 1]))
peak_row = m.iloc[peak_pos]

print("=== max DD episode ===")
print(f"peak equity {float(eq.iloc[peak_pos]):.2f} at {peak_row['exit_bj']} (trade#{peak_pos+1})")
print(f"trough equity {eq_at:.2f} at {row['exit_bj']} (trade#{i_pos+1})")
print(f"DD ${float(dd.iloc[i_pos]):.2f} = {float(dd_pct.iloc[i_pos]):.2f}% of peak")
print(f"trades in drawdown: {i_pos - peak_pos}")
print(f"calendar: {peak_row['exit_bj'].date()} -> {row['exit_bj'].date()}")

seg = m.iloc[peak_pos + 1 : i_pos + 1]
print(f"\nsegment n={len(seg)} pnl={seg['pnl'].sum():.2f} win_rate={(seg['pnl']>0).mean():.3f}")
print("by setup in DD:")
print(seg.groupby("setup").agg(n=("pnl", "size"), pnl=("pnl", "sum"), r=("r", "sum")).sort_values("pnl"))
print("\nby exit_reason in DD:")
print(seg.groupby("exit_reason").agg(n=("pnl", "size"), pnl=("pnl", "sum")).sort_values("pnl").head(10))

print("\n=== yearly money ===")
yr = m.groupby("year").agg(n=("pnl", "size"), pnl=("pnl", "sum"), r=("r", "sum"), win=("pnl", lambda s: (s > 0).mean()))
yr["ret_on_start"] = yr["pnl"] / 2700 * 100
print(yr.round(3).to_string())

print("\n=== worst months by pnl ===")
mo = m.groupby("month").agg(n=("pnl", "size"), pnl=("pnl", "sum"), r=("r", "sum"))
print(mo.sort_values("pnl").head(12).round(2).to_string())

print("\n=== overall by setup ===")
print(m.groupby("setup").agg(n=("pnl", "size"), pnl=("pnl", "sum"), r=("r", "sum"), win=("pnl", lambda s: (s>0).mean())).sort_values("pnl").round(3).to_string())

# Risk compounding: equity at peak vs start, risk money
print("\n=== risk sizing effect ===")
print(f"avg risk$ start third: {m.head(len(m)//3)['risk_money'].mean():.2f}")
print(f"avg risk$ mid third: {m.iloc[len(m)//3:2*len(m)//3]['risk_money'].mean():.2f}")
print(f"avg risk$ last third: {m.tail(len(m)//3)['risk_money'].mean():.2f}")
print(f"avg lots start/mid/last: {m.head(len(m)//3)['lots'].mean():.3f} / {m.iloc[len(m)//3:2*len(m)//3]['lots'].mean():.3f} / {m.tail(len(m)//3)['lots'].mean():.3f}")
print(f"max concurrent margin% {m['margin_used'].max() if 'margin_used' in m.columns else 'n/a'}")

# Rolling max DD path: how long underwater
under = dd > 0
# recovery after trough
after = eq.iloc[i_pos:]
rec = after[after >= peak_before]
if len(rec):
    rec_i = rec.index[0]
    # map to position
    rec_pos = m.index.get_loc(rec_i) if rec_i in m.index else None
    print(f"\nrecovered to prior peak? yes at {m.loc[rec_i, 'exit_bj'] if rec_i in m.index else '?'}")
else:
    print("\nrecovered to prior peak? NO by end of sample")
    print(f"end equity {float(eq.iloc[-1]):.2f} vs peak {peak_before:.2f}")

# R drawdown
r_eq = m["r"].cumsum()
r_peak = r_eq.cummax()
r_dd = r_peak - r_eq
print(f"\nR maxDD {float(r_dd.max()):.2f}R at {m.iloc[int(np.argmax(r_dd.to_numpy()))]['exit_bj']}")

# consecutive losses around trough
print("\nlast 15 trades into trough:")
cols = ["exit_bj", "setup", "side", "r", "pnl", "exit_reason", "lots", "risk_money"]
print(seg.tail(15)[cols].to_string(index=False))
