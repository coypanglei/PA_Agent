import numpy as np
import pandas as pd

from pa_engine.data.store import HISTORY_DIR, load_df

m15 = load_df("XAUUSD", "M15")
m1 = load_df("XAUUSD", "M1")
bak = pd.read_parquet(HISTORY_DIR / "XAUUSD_M1.parquet.bak_before_csv_20261205")
print("m15 last", pd.to_datetime(m15.ts.iloc[-5:].values, unit="ms", utc=True).tolist())
print("m1 bak range", pd.to_datetime(bak.ts.min(), unit="ms", utc=True), "->", pd.to_datetime(bak.ts.max(), unit="ms", utc=True))
print("m1 new range", pd.to_datetime(m1.ts.min(), unit="ms", utc=True), "->", pd.to_datetime(m1.ts.max(), unit="ms", utc=True))

t = int(bak.ts.iloc[1000])
print("probe bak", pd.to_datetime(t, unit="ms", utc=True), "close", float(bak.loc[bak.ts == t, "close"].iloc[0]))
hit = m1[m1.ts == t]
print("exact new hits", len(hit), float(hit.close.iloc[0]) if len(hit) else None)

i = int(np.searchsorted(m1.ts.to_numpy(), t))
print(
    "nearest new",
    pd.to_datetime(m1.ts.iloc[max(0, i - 1) : i + 2].values, unit="ms", utc=True).tolist(),
    m1.close.iloc[max(0, i - 1) : i + 2].tolist(),
)

# Offsets that maximize exact-minute matches on bak overlap
bak_set = set(bak.ts.astype(np.int64).tolist())
m1_set = set(m1.ts.astype(np.int64).tolist())
print("exact bak∩new", len(bak_set & m1_set), "of bak", len(bak_set))
for hours in range(-12, 13):
    shifted = {x + hours * 3_600_000 for x in bak_set}
    n = len(shifted & m1_set)
    if n > 1000:
        print(f"  shift {hours:+d}h matches {n}")

start = int(pd.Timestamp("2026-01-01", tz="UTC").timestamp() * 1000)
end = int(m1.ts.max())
sub = m15[(m15.ts >= start) & (m15.ts < end)]
m1ts = m1.ts.to_numpy()
ok = 0
step = 1
for ts in sub.ts.to_numpy()[::step]:
    a = np.searchsorted(m1ts, ts, side="left")
    z = np.searchsorted(m1ts, ts + 900_000, side="left")
    if z > a:
        ok += 1
print("full m15 bars with m1 inside", ok, "/", len(sub), "=", round(ok / max(len(sub), 1), 3))

# Compare OHLC on a day that should exist in both: 2026-09-01 12:00 UTC
probe = int(pd.Timestamp("2026-09-01 12:00:00", tz="UTC").timestamp() * 1000)
print("m15@probe", m15[m15.ts == probe][["open", "high", "low", "close"]].head())
print("m1@probe", m1[m1.ts == probe][["open", "high", "low", "close"]].head())
print("bak@probe", bak[bak.ts == probe][["open", "high", "low", "close"]].head())
