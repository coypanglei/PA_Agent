"""Show whether Cursor DeepSeek Harness is burning credits (not live LLM).

    python tools/dsh_credit_audit.py
    python tools/dsh_credit_audit.py --minutes 60
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

BJ = timezone(timedelta(hours=8))
HARNESS = Path.home() / ".cursor" / "projects" / "d-project-py-project-dsh-plun" / "agent-transcripts"
WS_ROOT = Path(__file__).resolve().parents[2]  # dsh plun
LIVE_HINT = re.compile(r"eng_live|pa_engine|v038|DeepSeek|Harness|Jet Hub|credits?", re.I)


def _recent_transcripts(minutes: int) -> list[Path]:
    if not HARNESS.exists():
        return []
    cut = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    out: list[Path] = []
    for p in HARNESS.rglob("*.jsonl"):
        try:
            if datetime.fromtimestamp(p.stat().st_mtime, timezone.utc) >= cut:
                out.append(p)
        except OSError:
            continue
    return sorted(out, key=lambda x: x.stat().st_mtime, reverse=True)


def _scan_live_llm_flags() -> list[str]:
    hits: list[str] = []
    params = WS_ROOT / "PA_Agent6.24（激进但机会多）" / "PA_Agent" / "params"
    for p in params.glob("v*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        llm = d.get("llm") or {}
        if any(llm.get(k) for k in ("context", "veto", "tp1")):
            hits.append(f"{p.name}: llm on ({llm})")
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=120)
    args = ap.parse_args()

    live_on = _scan_live_llm_flags()
    print("live pa_engine LLM flags:")
    if live_on:
        for h in live_on:
            print(f"  WARN {h}")
    else:
        print("  all recent params: context/veto/tp1 off (or absent)")

    files = _recent_transcripts(args.minutes)
    print(f"\nCursor agent transcripts touched in last {args.minutes}m: {len(files)}")
    roles: Counter = Counter()
    for p in files[:12]:
        mtime = datetime.fromtimestamp(p.stat().st_mtime, BJ).strftime("%H:%M")
        n = 0
        try:
            with p.open(encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    n += 1
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    roles[str(o.get("role") or o.get("type") or "?")] += 1
        except OSError:
            continue
        print(f"  {mtime}  lines≈{n}  {p.parent.name}/{p.name}")

    if roles:
        print("role mix:", " ".join(f"{k}={v}" for k, v in roles.most_common(8)))
    print("\nnote: Jet Hub / DeepSeek Harness session burn ≠ eng_live. "
          "If live LLM flags are off, credit drop is from Cursor chat/agents.")
    return 1 if live_on else 0


if __name__ == "__main__":
    raise SystemExit(main())
