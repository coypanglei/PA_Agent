"""PA → TMGM MT5 bridge CLI (XAUUSD + 15m primary).

Examples::

    pip install MetaTrader5

    python tools/pa_mt5_bridge.py status
    python tools/pa_mt5_bridge.py dry-run --entry 2650 --sl 2640 --tp 2662 --buy
    python tools/pa_mt5_bridge.py execute-json records/mt5_inbox/sample.json
    python tools/pa_mt5_bridge.py watch-inbox
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.config.paths import MT5_SIGNALS_INBOX_DIR, SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.mt5_bridge.executor import execute_decision  # noqa: E402
from pa_agent.mt5_bridge.inbox_worker import poll_inbox, process_inbox_file  # noqa: E402
from pa_agent.mt5_bridge.position_manager import process_open_plans  # noqa: E402
from pa_agent.mt5_bridge.ipc_lock import Mt5IpcLockTimeout, mt5_ipc_lock  # noqa: E402
from pa_agent.mt5_bridge.session import Mt5Session  # noqa: E402


def cmd_status(_: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    cfg = settings.mt5_execution
    sess = Mt5Session(terminal_path=cfg.terminal_path)
    sess.connect()
    try:
        import MetaTrader5 as mt5  # type: ignore[import]

        acc = mt5.account_info()
        term = mt5.terminal_info()
        sym = sess.ensure_symbol(cfg.symbol)
        tick = mt5.symbol_info_tick(cfg.symbol)
        print(f"terminal     : {term.name if term else '?'}")
        print(f"connected    : {term.connected if term else '?'}")
        print(f"account      : {acc.login if acc else '?'}  {acc.server if acc else ''}")
        print(f"equity       : {acc.equity if acc else '?'}")
        print(f"margin_level : {acc.margin_level if acc else '?'}")
        print(f"symbol       : {cfg.symbol}  digits={sym.digits}")
        if tick:
            print(f"tick         : bid={tick.bid} ask={tick.ask}")
        print(f"bridge       : dry_run={cfg.dry_run} risk%={cfg.risk_percent_per_trade}")
        print(f"legs         : mode={cfg.entry_legs_mode} a_ratio={cfg.leg_a_volume_ratio}")
    finally:
        sess.disconnect()
    return 0


def cmd_dry_run(args: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    cfg = settings.mt5_execution
    decision = {
        "order_type": "市价单",
        "order_direction": "做多" if args.buy else "做空",
        "entry_price": args.entry,
        "stop_loss_price": args.sl,
        "take_profit_price": args.tp,
    }
    if args.tp2 is not None:
        decision["take_profit_price_2"] = args.tp2
    res = execute_decision(decision, settings=cfg, risk_settings=settings.risk)
    print(res.message)
    return 0 if res.ok else 1


def cmd_execute_json(args: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    cfg = settings.mt5_execution
    path = Path(args.path)
    print(process_inbox_file(path, settings=cfg))
    return 0


def cmd_watch_inbox(args: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    cfg = settings.mt5_execution
    inbox = Path(args.inbox or MT5_SIGNALS_INBOX_DIR)
    inbox.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    print(f"Watching PA inbox {inbox} (poll {args.interval}s)...")
    while True:
        for line in poll_inbox(settings=cfg, inbox_dir=inbox, seen=seen):
            print(line)
        time.sleep(args.interval)


def cmd_serve(args: argparse.Namespace) -> int:
    """Run inbox executor + leg-B position manager (typical PA companion process)."""
    settings = load_settings(SETTINGS_JSON_PATH)
    cfg = settings.mt5_execution
    inbox = Path(args.inbox or MT5_SIGNALS_INBOX_DIR)
    inbox.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    pos_min_s = float(args.positions_interval or 0.0)
    pos_mode = (
        "every inbox tick (same MT5 session)"
        if pos_min_s <= 0
        else f"min every {pos_min_s}s (same MT5 session)"
    )
    print(
        f"PA MT5 serve: inbox={inbox} tick={args.inbox_interval}s "
        f"open_plans={pos_mode} dry_run={cfg.dry_run}"
    )
    last_positions_mono = 0.0
    while True:
        try:
            with mt5_ipc_lock(timeout_s=60.0):
                sess = Mt5Session(terminal_path=cfg.terminal_path)
                try:
                    sess.connect()
                    for line in poll_inbox(
                        settings=cfg, inbox_dir=inbox, seen=seen, session=sess
                    ):
                        print(f"[inbox] {line}")
                    now = time.monotonic()
                    run_positions = pos_min_s <= 0 or (now - last_positions_mono) >= pos_min_s
                    if run_positions:
                        plans = __import__(
                            "pa_agent.mt5_bridge.plans_store", fromlist=["list_plans"]
                        ).list_plans()
                        if plans:
                            by_magic: dict[int, int] = {}
                            for pl in plans:
                                by_magic[int(pl.magic)] = by_magic.get(int(pl.magic), 0) + 1
                            print(
                                f"[trail] open_plans by magic: "
                                + ", ".join(f"M{m}={n}" for m, n in sorted(by_magic.items())),
                                flush=True,
                            )
                        for line in process_open_plans(cfg, dry_run=cfg.dry_run):
                            print(f"[trail] {line}")
                        last_positions_mono = now
                finally:
                    sess.disconnect()
        except Mt5IpcLockTimeout as exc:
            print(f"[serve] MT5 lock busy, retry next tick: {exc}", flush=True)
        time.sleep(args.inbox_interval)


def main() -> int:
    p = argparse.ArgumentParser(description="PA MT5 execution bridge")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="TMGM connection + XAUUSD tick").set_defaults(func=cmd_status)
    p_dr = sub.add_parser("dry-run", help="Test decision with settings (respects dry_run flag)")
    p_dr.add_argument("--entry", type=float, required=True)
    p_dr.add_argument("--sl", type=float, required=True)
    p_dr.add_argument("--tp", type=float, required=True)
    p_dr.add_argument("--buy", action="store_true")
    p_dr.add_argument("--sell", action="store_true")
    p_dr.add_argument("--tp2", type=float, default=None, help="Optional TP2 for plan metadata")
    p_dr.set_defaults(func=cmd_dry_run)
    p_ex = sub.add_parser("execute-json", help="Execute decision JSON file")
    p_ex.add_argument("path")
    p_ex.set_defaults(func=cmd_execute_json)
    p_w = sub.add_parser("watch-inbox", help="Poll records/mt5_inbox/*.json")
    p_w.add_argument("--inbox", default="")
    p_w.add_argument("--interval", type=float, default=1.0)
    p_w.set_defaults(func=cmd_watch_inbox)
    p_sv = sub.add_parser("serve", help="watch-inbox + watch-positions for PA GUI runs")
    p_sv.add_argument("--inbox", default="")
    p_sv.add_argument("--inbox-interval", type=float, default=2.0)
    p_sv.add_argument("--positions-interval", type=float, default=30.0)
    p_sv.set_defaults(func=cmd_serve)

    def cmd_watch_positions(args: argparse.Namespace) -> int:
        settings = load_settings(SETTINGS_JSON_PATH)
        cfg = settings.mt5_execution
        sess = Mt5Session(terminal_path=cfg.terminal_path)
        sess.connect()
        try:
            if args.once:
                for line in process_open_plans(cfg, dry_run=cfg.dry_run):
                    print(line)
                return 0
            print(f"Managing leg B trails (poll {args.interval}s, dry_run={cfg.dry_run})...")
            while True:
                for line in process_open_plans(cfg, dry_run=cfg.dry_run):
                    print(line)
                time.sleep(args.interval)
        finally:
            sess.disconnect()

    p_pos = sub.add_parser(
        "watch-positions",
        help="Trail leg B after tp1_trail entry (run alongside PA)",
    )
    p_pos.add_argument("--interval", type=float, default=30.0)
    p_pos.add_argument("--once", action="store_true", help="Single pass then exit")
    p_pos.set_defaults(func=cmd_watch_positions)

    args = p.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
