"""One-screen live status for a pa_engine instance. No notify, no LLM.

    python tools/eng_status.py --tag v030
    python tools/eng_status.py --tag v030 --since today
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pa_engine.config import ROOT, load_params  # noqa: E402
from tools.eng_live_monitor import (  # noqa: E402
    BAR_LAG_MAX,
    DATA,
    LOG_ROOT,
    STALE_SEC,
    _market_closed,
    _read,
    running_tags,
)

BJ = timezone(timedelta(hours=8))


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _fmt_ms(ms: int) -> str:
    if not ms:
        return "-"
    return datetime.fromtimestamp(ms / 1000, BJ).strftime("%m-%d %H:%M")


def _since_ms(s: str) -> int:
    if s in ("today", "今日"):
        d = datetime.now(BJ).date()
        return _ms(datetime(d.year, d.month, d.day, tzinfo=BJ))
    return _ms(datetime.fromisoformat(s).replace(tzinfo=BJ))


def _today_counts(events: Path, version: str, start_ms: int) -> tuple[Counter, Counter]:
    c: Counter = Counter()
    veto: Counter = Counter()
    if not events.exists():
        return c, veto
    with events.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if int(e.get("ts") or 0) < start_ms:
                continue
            # tag file is already scoped; prefer matching params when present
            p = e.get("params")
            if version and version != "?" and p not in (None, version):
                continue
            kind = e.get("kind") or "?"
            c[kind] += 1
            if kind == "veto":
                veto[str(e.get("reason") or "?")] += 1
            elif kind == "place_skip":
                why = str(e.get("why") or "place_skip")
                veto[why.split()[0]] += 1
    return c, veto


def _mt5_line() -> str:
    try:
        import MetaTrader5 as mt5
    except Exception as exc:  # noqa: BLE001
        return f"MT5: import fail ({exc})"
    if not mt5.initialize():
        return f"MT5: init fail {mt5.last_error()}"
    try:
        info, acct = mt5.terminal_info(), mt5.account_info()
        ok = bool(info and info.connected)
        eq = f"{acct.equity:.2f}" if acct else "-"
        login = getattr(acct, "login", "-")
        server = getattr(acct, "server", "-")
        return f"MT5: {'OK' if ok else 'DOWN'} login={login} equity={eq} server={server}"
    finally:
        mt5.shutdown()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="v030")
    ap.add_argument("--since", default="today", help="today | YYYY-MM-DD (Beijing)")
    ap.add_argument("--no-mt5", action="store_true")
    args = ap.parse_args()

    now = int(time.time() * 1000)
    running = running_tags()
    pid = running.get(args.tag)
    health = _read(LOG_ROOT / args.tag / "health.json")
    state = _read(DATA / f"engine_state_{args.tag}.json")
    version = str(health.get("params") or "?")
    age_s = (now - int(health.get("ts") or 0)) / 1000 if health else 1e9
    last_bar = int(health.get("last_bar_ts") or 0)
    lag_bars = (now - last_bar) / (15 * 60 * 1000) if last_bar else None
    book = health.get("book") or state.get("book") or {}
    n_open = len(state.get("trades") or {})
    errs = int(health.get("errors") or 0)

    problems = []
    if not pid:
        problems.append("process missing")
    if not health:
        problems.append("no health.json")
    elif age_s > STALE_SEC:
        problems.append(f"health stale {age_s/60:.0f}m")
    if errs:
        problems.append(f"errors={errs}")
    if lag_bars is not None and lag_bars > BAR_LAG_MAX and not _market_closed(now):
        problems.append(f"bar lag {lag_bars:.0f}")

    start = _since_ms(args.since)
    counts, veto_reasons = _today_counts(LOG_ROOT / args.tag / "events.jsonl", version, start)

    try:
        llm = load_params(version).llm if version not in ("?",) else None
    except Exception:  # noqa: BLE001
        llm = None

    verdict = "OK" if not problems else "WARN" if pid and health else "DOWN"
    print(f"[{verdict}] tag={args.tag} params={version} pid={pid or '-'}")
    print(f"health age={age_s:.0f}s  errors={errs}  last_error={health.get('last_error') or '-'}")
    print(f"last_bar={_fmt_ms(last_bar)}  lag={'-' if lag_bars is None else f'{lag_bars:.1f} bars'}  open={n_open}")
    print(f"book day={book.get('day')}  realized_r={book.get('realized_r')}  "
          f"consec_loss={book.get('consecutive_losses')}")
    if llm is not None:
        print(f"llm context={llm.context} veto={llm.veto} tp1={llm.tp1}")
    print(f"since {_fmt_ms(start)}: bar={counts.get('bar',0)} placed={counts.get('placed',0)} "
          f"filled={counts.get('filled',0)} closed={counts.get('closed',0)} "
          f"blocked={counts.get('blocked',0)} veto={counts.get('veto',0)} "
          f"place_skip={counts.get('place_skip',0)}")
    if veto_reasons:
        print("rejects: " + " ".join(f"{k}×{v}" for k, v in veto_reasons.most_common(8)))
    if not args.no_mt5:
        print(_mt5_line())
    if problems:
        print("problems: " + "; ".join(problems))
        return 2 if "process missing" in problems or "no health.json" in problems else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
