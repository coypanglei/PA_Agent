"""Poll headless/serve + open_plans + execution log (pre-TP1 trail)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.config.paths import LOGS_DIR, MT5_OPEN_PLANS_DIR, SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.mt5_bridge.ipc_lock import Mt5IpcLockTimeout, mt5_ipc_lock  # noqa: E402
from pa_agent.mt5_bridge.plans_store import LEG_COMMENT_SINGLE  # noqa: E402
from pa_agent.mt5_bridge.position_manager import tp1_reached  # noqa: E402
from pa_agent.mt5_bridge.session import Mt5Session  # noqa: E402


def _pids() -> dict[str, list[int]]:
    out: dict[str, list[int]] = {"headless": [], "serve": []}
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -match 'pa_headless|pa_mt5_bridge' } | "
        "Select-Object ProcessId, CommandLine"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
            cwd=str(ROOT),
        )
        for line in (proc.stdout or "").splitlines():
            if "pa_headless" in line:
                parts = line.strip().split()
                if parts and parts[0].isdigit():
                    out["headless"].append(int(parts[0]))
            if "pa_mt5_bridge" in line and "serve" in line:
                parts = line.strip().split()
                if parts and parts[0].isdigit():
                    out["serve"].append(int(parts[0]))
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def _plans() -> list[dict]:
    rows: list[dict] = []
    if not MT5_OPEN_PLANS_DIR.is_dir():
        return rows
    for p in sorted(MT5_OPEN_PLANS_DIR.glob("*.json")):
        try:
            rows.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return rows


def _mt5_ticket_snapshot(plan: dict) -> str | None:
    """Live bid/ask, SL, vol; TP1 proximity for one open plan."""
    try:
        cfg = load_settings(SETTINGS_JSON_PATH).mt5_execution
        magic = int(plan.get("magic") or getattr(cfg, "magic_number", 0))
        sym = str(plan.get("symbol") or cfg.symbol)
        tp1 = float(plan["tp1"])
        with mt5_ipc_lock(timeout_s=12.0):
            sess = Mt5Session(terminal_path=cfg.terminal_path)
            sess.connect()
            try:
                import MetaTrader5 as mt5  # type: ignore[import]

                tick = mt5.symbol_info_tick(sym)
                if tick is None:
                    return "mt5: no tick"
                bid, ask = float(tick.bid), float(tick.ask)
                hit = tp1_reached(
                    type("P", (), {"is_buy": bool(plan.get("is_buy")), "tp1": tp1})(),
                    bid=bid,
                    ask=ask,
                )
                pos = None
                ticket = plan.get("ticket_a")
                if ticket:
                    rows = mt5.positions_get(ticket=int(ticket))
                    if rows:
                        pos = rows[0]
                if pos is None:
                    for p in mt5.positions_get(symbol=sym) or ():
                        if int(p.magic) == magic and str(p.comment or "").startswith(
                            LEG_COMMENT_SINGLE
                        ):
                            pos = p
                            break
                dist = ask - tp1 if not plan.get("is_buy") else tp1 - bid
                chunk = (
                    f"mt5 bid={bid:.2f} ask={ask:.2f} "
                    f"tp1={tp1:.2f} dist_ask={dist:+.2f} "
                    f"tp1_hit={hit}"
                )
                if pos is not None:
                    chunk += (
                        f" | ticket={pos.ticket} vol={pos.volume}"
                        f" sl={float(pos.sl or 0):.2f} profit={pos.profit:.2f}"
                    )
                else:
                    chunk += " | NO_POSITION"
                return chunk
            finally:
                sess.disconnect()
    except Mt5IpcLockTimeout:
        return "mt5: ipc busy"
    except Exception as exc:  # noqa: BLE001
        return f"mt5: err {exc}"


def _recent_exec_events(n: int = 8) -> list[dict]:
    path = LOGS_DIR / "mt5_execution.jsonl"
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    out: list[dict] = []
    for line in lines[-n:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def snapshot() -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pids = _pids()
    plans = _plans()
    lines = [
        f"=== {ts} ===",
        f"headless: {pids['headless'] or 'DOWN'}",
        f"serve: {pids['serve'] or 'DOWN'}",
    ]
    for pl in plans:
        lines.append(
            "plan "
            f"{pl.get('plan_id')}: tp1_done={pl.get('tp1_partial_done')} "
            f"mfe={pl.get('mfe_mark_price')} "
            f"pre_trail_bar={pl.get('last_pre_tp1_trail_bar_time')} "
            f"entry={pl.get('entry')} sl={pl.get('stop')} tp1={pl.get('tp1')}"
        )
        live = _mt5_ticket_snapshot(pl)
        if live:
            lines.append(f"  {live}")
    if not plans:
        lines.append("plan: (none)")
    ev = _recent_exec_events(20)
    plan_ids = {str(p.get("plan_id")) for p in plans if p.get("plan_id")}
    for e in reversed(ev):
        if e.get("event") not in (
            "plan_manage",
            "tp1_partial_close",
            "trail_sl_update",
            "trail_breakeven",
            "plan_closed",
        ):
            continue
        pid = str(e.get("plan_id") or e.get("record_id") or "")
        if plan_ids and pid and pid not in plan_ids:
            continue
        lines.append(f"exec: {e.get('event')} {e.get('message', '')[:120]}")
        if sum(1 for x in lines if x.startswith("exec:")) >= 6:
            break
    tail = (LOGS_DIR / "mt5_serve.log")
    if tail.is_file():
        serve_lines = tail.read_text(encoding="utf-8", errors="replace").splitlines()
        for sl in serve_lines[-5:]:
            if "trail" in sl.lower() or "pre-tp1" in sl.lower() or "[trail]" in sl.lower():
                lines.append(f"serve: {sl[-160:]}")
    return "\n".join(lines)


def main() -> int:
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--interval", type=float, default=30.0)
    p.add_argument("--rounds", type=int, default=20, help="0 = forever")
    p.add_argument("--out", type=Path, default=LOGS_DIR / "tp1_watch.log")
    args = p.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    while args.rounds == 0 or n < args.rounds:
        block = snapshot() + "\n"
        print(block, flush=True)
        with open(args.out, "a", encoding="utf-8") as fh:
            fh.write(block)
        n += 1
        if args.rounds == 0 or n < args.rounds:
            time.sleep(max(5.0, args.interval))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())