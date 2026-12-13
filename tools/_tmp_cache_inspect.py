import sqlite3
from pathlib import Path

c = sqlite3.connect("data/llm_cache.sqlite")
tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print("tables", tables)
for t in tables:
    n = c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(t, n)
    cols = [x[1] for x in c.execute(f"PRAGMA table_info({t})").fetchall()]
    print(" cols", cols)
    if "model" in cols:
        print(" models", c.execute(f"SELECT model, COUNT(*) FROM {t} GROUP BY model").fetchall())
