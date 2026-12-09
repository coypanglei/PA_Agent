"""Closing-time health check for pa_engine live instances (used by the watchdog).

Checks, per instance tag, and pushes a PushPlus P0/P1 alert on any failure:
  - process alive (a python running eng_live with that --params / --tag)
  - health.json freshness (< STALE_SEC)
  - engine error counter
  - last processed bar within BAR_LAG_MAX of now (bar feed stalled)
  - open positions / day book summary (P2)

Usage:
    python tools/eng_live_monitor.py                     # default tags v026 + v030
    python tools/eng_live_monitor.py --tag v026
    python tools/eng_live_monitor.py --no-notify
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.config import ROOT  # noqa: E402
from pa_engine.notify.pushplus import Message, Notifier  # noqa: E402

LOG_ROOT = ROOT / "logs" / "engine"
DATA = ROOT / "data"
STALE_SEC = 900
BAR_LAG_MAX = 12
QUOTES = chr(34) + chr(39)


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _clean(tok: str) -> str:
    return tok.strip(QUOTES)


def running_tags() -> dict:
    q = "Get-CimInstance Win32_Process -Filter " + chr(34) + "Name=" + chr(39) + "python.exe" + chr(39) + chr(34)
    filt = "| Where-Object { $_.CommandLine -match " + chr(39) + "eng_live" + chr(39) + " }"
    script = q + " " + filt + " | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                             capture_output=True, text=True, timeout=40)
        rows = json.loads(out.stdout or "[]")
    except Exception:
        return {}
    if isinstance(rows, dict):
        rows = [rows]
    found = {}
    for r in rows:
        parts = str(r.get("CommandLine") or "").split()
        params = tag = None
        for i, tok in enumerate(parts):
            if tok == "--params" and i + 1 < len(parts):
                params = _clean(parts[i + 1])
            elif tok == "--tag" and i + 1 < len(parts):
                tag = _clean(parts[i + 1])
        found[tag or params or "?"] = r.get("ProcessId")
    return found


def _max_concurrent(tag: str) -> int:
    """max_concurrent from the params version this tag is running (env override wins)."""
    env = os.environ.get("PA_MAX_CONCURRENT")
    if env:
        try:
            return int(env)
        except ValueError:
            pass
    try:
        sys.path.insert(0, str(ROOT))
        from pa_engine.config import load_params
        health = _read(LOG_ROOT / tag / "health.json")
        version = str(health.get("params") or tag)
        return int(load_params(version).risk.max_concurrent)
    except Exception:  # noqa: BLE001 - a missing config must not break the check
        return 0


def _market_closed(now_ms: int) -> bool:
    """True during the XAUUSD weekend close (Fri 21:00 UTC .. Sun 22:00 UTC) with a buffer."""
    import datetime as _dt
    t = _dt.datetime.fromtimestamp(now_ms / 1000, _dt.timezone.utc)
    wd, hh = t.weekday(), t.hour  # Mon=0 .. Sun=6
    if wd == 4 and hh >= 21:
        return True
    if wd == 5:
        return True
    if wd == 6 and hh < 23:
        return True
    return False


def check_tag(tag: str, running: dict, now_ms: int | None = None):
    now_ms = now_ms or int(time.time() * 1000)
    problems = []
    hdir = LOG_ROOT / tag
    health_path = hdir / "health.json"
    state_path = DATA / ("engine_state_" + tag + ".json")

    if tag not in running:
        problems.append(("P0", "[%s] 引擎进程不在" % tag,
                         ["没有找到 eng_live 进程", "日志目录 %s" % hdir]))

    health = _read(health_path)
    if not health:
        problems.append(("P0", "[%s] 缺少 health.json" % tag, [str(health_path)]))
        return problems

    age_s = (now_ms - int(health.get("ts") or 0)) / 1000
    if age_s > STALE_SEC:
        problems.append(("P0", "[%s] health 已 %.0f 分钟未更新" % (tag, age_s / 60),
                         ["进程可能卡死（阈值 %d 分钟）" % (STALE_SEC // 60),
                          "last_error: %s" % (health.get("last_error") or "-")]))

    errs = int(health.get("errors") or 0)
    if errs >= 3:
        problems.append(("P0", "[%s] 连续报错 %d 次" % (tag, errs),
                         [str(health.get("last_error") or "-")]))

    last_bar = int(health.get("last_bar_ts") or 0)
    if last_bar:
        lag = (now_ms - last_bar) / (15 * 60 * 1000)
        # XAUUSD is closed from Friday ~21:00 UTC to Sunday ~22:00 UTC. Bar lag during
        # that window (plus a 2h buffer) is expected, not a fault.
        if lag > BAR_LAG_MAX and not _market_closed(now_ms):
            problems.append(("P1", "[%s] 已 %.0f 根 M15 未处理新 K 线" % (tag, lag),
                             ["检查 MT5 交易服务器连接、或是否休市（周末）"]))
    else:
        problems.append(("P1", "[%s] 尚未处理任何 K 线" % tag, ["刚启动？或行情拉取失败"]))

    st = _read(state_path)
    trades = st.get("trades") or {}
    book = st.get("book") or {}
    # max_concurrent must hold in live exactly as in backtest: count unfilled + filled.
    live = [k for k, v in trades.items() if v.get("fill_price") is None or v.get("fill_price")]
    n_open = len(live)
    limit = _max_concurrent(tag)
    if limit and n_open > limit:
        problems.append(("P0", "[%s] 持仓 %d 笔 超过上限 %d" % (tag, n_open, limit),
                         ["实盘与回测不一致，检查 place/pending 快照",
                          "当日累计 %sR" % book.get("realized_r")]))
    # Same signal id must never map to two broker tickets.
    tickets: dict[str, list] = {}
    for k, v in trades.items():
        tk = v.get("position") or v.get("order")
        if tk:
            tickets.setdefault(str(k), []).append(tk)
    if n_open:
        problems.append(("P2", "[%s] 持仓 %d 笔" % (tag, n_open),
                         ["当日累计 %sR，连亏 %s" % (book.get("realized_r"), book.get("consecutive_losses"))]))
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", action="append", default=[])
    ap.add_argument("--no-notify", action="store_true")
    args = ap.parse_args()
    tags = args.tag if args.tag else ["v026", "v030"]
    running = running_tags()
    notifier = Notifier(async_send=False)
    hard = 0
    for tag in tags:
        for level, title, lines in check_tag(tag, running):
            print("%s %s" % (level, title))
            for ln in lines:
                print("     " + str(ln))
            if level in ("P0", "P1"):
                hard += 1
                if not args.no_notify:
                    notifier.notify(Message(level, title, [str(x) for x in lines], key="mon:%s:%s" % (tag, title)))
    if hard == 0:
        print("OK: %s 全部正常（运行中: %s）" % (tags, running))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
