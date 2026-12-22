"""Start or stop the live engine from the session clock and account exposure.

Weekdays, from 20 minutes before ``session.entry_start`` until ``session.entry_end``,
the guard keeps MT5, the live engine, and PushPlus on. At or after ``entry_end`` it
stops them only when MT5 shows no positions and no pending orders. Open exposure
keeps the engine running so stops and session flatten can still be managed.

    python tools/engine_session_guard.py --params v065 --tag v062
    python tools/engine_session_guard.py --params v065 --tag v062 --dry-run
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pa_engine.config import load_params  # noqa: E402
from pa_engine.live.market_hours import is_weekend_closed  # noqa: E402

START_LEAD_MIN = 20
SETTINGS = ROOT / "config" / "settings.json"
STOP_FLAG = ROOT / "logs" / "engine" / "STOPPED"
LOG = ROOT / "logs" / "engine" / "session_guard.log"
MT5_EXE = Path(r"C:\Program Files\TMGM MT5 Terminal\terminal64.exe")


@dataclass(frozen=True)
class Exposure:
    known: bool
    positions: int = 0
    orders: int = 0

    @property
    def flat(self) -> bool:
        return self.known and self.positions == 0 and self.orders == 0


def _minutes(hhmm: str) -> int:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return hour * 60 + minute


def decide(now: datetime, *, entry_start: str, entry_end: str, weekend: bool,
           exposure: Exposure, lead_min: int = START_LEAD_MIN) -> str:
    """Return ``start``, ``stop``, or ``hold``.

    ``hold`` means leave the current processes alone: either exposure is still
    open after the entry window, or MT5 could not be queried.
    """
    if weekend:
        return "stop" if exposure.flat else "hold"
    local_min = now.hour * 60 + now.minute
    start_min = _minutes(entry_start) - lead_min
    end_min = _minutes(entry_end)
    if start_min <= local_min < end_min:
        return "start"
    if not exposure.known:
        return "hold"
    if exposure.flat:
        return "stop"
    return "hold"


def _log(line: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"{stamp} {line}\n")
    print(line)


def set_push(enabled: bool) -> None:
    cfg = json.loads(SETTINGS.read_text(encoding="utf-8"))
    push = dict(cfg.get("pushplus") or {})
    if bool(push.get("enabled")) == enabled:
        return
    push["enabled"] = enabled
    cfg["pushplus"] = push
    SETTINGS.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_exposure() -> Exposure:
    try:
        import MetaTrader5 as mt5
    except Exception:
        return Exposure(False)
    if not mt5.initialize():
        return Exposure(False)
    try:
        positions = mt5.positions_get()
        orders = mt5.orders_get()
        if positions is None or orders is None:
            return Exposure(False)
        return Exposure(True, len(positions), len(orders))
    finally:
        mt5.shutdown()


def _engine_running(tag: str) -> bool:
    cmd = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -match 'eng_live\\.py' -and $_.CommandLine -match '--tag\\s+"
        + tag + "' } | Select-Object -ExpandProperty ProcessId"
    )
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", cmd], text=True, stderr=subprocess.DEVNULL
    )
    return bool(out.strip())


def _mt5_running() -> bool:
    out = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command",
         "if (Get-Process -Name terminal64 -ErrorAction SilentlyContinue) { 'yes' }"],
        text=True, stderr=subprocess.DEVNULL,
    )
    return "yes" in out


def _run_ps1(name: str, extra: list[str] | None = None) -> None:
    script = ROOT / "tools" / name
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
    if extra:
        args.extend(extra)
    subprocess.check_call(args, cwd=str(ROOT))


def _close_mt5() -> None:
    subprocess.check_call(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter \"Name='terminal64.exe'\" | "
         "Where-Object { $_.CommandLine -match 'TMGM MT5 Terminal' } | "
         "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
    )


def _push_enabled() -> bool:
    try:
        cfg = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool((cfg.get("pushplus") or {}).get("enabled"))


def apply(action: str, *, params: str, tag: str, dry_run: bool) -> None:
    if action == "start":
        if _engine_running(tag) and _mt5_running() and _push_enabled() and not STOP_FLAG.exists():
            _log(f"already started params={params} tag={tag}")
            return
        if dry_run:
            _log(f"dry-run start params={params} tag={tag}")
            return
        set_push(True)
        _run_ps1("start_engine_live.ps1", ["-Params", params, "-Tag", tag])
        _log(f"start params={params} tag={tag}")
        return
    if action == "hold":
        _log(f"hold params={params} tag={tag}")
        return
    if (not _engine_running(tag)) and (not _mt5_running()) and (not _push_enabled()) and STOP_FLAG.exists():
        _log(f"already stopped params={params} tag={tag}")
        return
    if dry_run:
        _log(f"dry-run stop params={params} tag={tag}")
        return
    set_push(False)
    _run_ps1("stop_engine_live.ps1")
    _close_mt5()
    _log(f"stop params={params} tag={tag}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default="v065")
    ap.add_argument("--tag", default="v062")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    params = load_params(args.params)
    tz = timezone(timedelta(hours=params.session.tz_offset_hours))
    now = datetime.now(tz)
    weekend = is_weekend_closed()
    in_entry_window = False
    if not weekend:
        local_min = now.hour * 60 + now.minute
        start_min = _minutes(params.session.entry_start) - START_LEAD_MIN
        in_entry_window = start_min <= local_min < _minutes(params.session.entry_end)

    if in_entry_window:
        exposure = Exposure(False)
        action = "start"
    else:
        # Outside the entry window, never close MT5 until exposure is known and flat.
        if _mt5_running():
            exposure = read_exposure()
        elif _engine_running(args.tag) or not STOP_FLAG.exists():
            exposure = Exposure(False)
        else:
            exposure = Exposure(True, 0, 0)
        action = decide(
            now,
            entry_start=params.session.entry_start,
            entry_end=params.session.entry_end,
            weekend=weekend,
            exposure=exposure,
        )
        # Engine died after the entry window while exposure is unknown: bring MT5
        # back so the next check can see positions instead of guessing flat.
        if action == "hold" and not exposure.known and not _mt5_running():
            if args.dry_run:
                _log("dry-run hold: MT5 down, exposure unknown")
                return 0
            set_push(True)
            _run_ps1("start_engine_live.ps1", ["-Params", args.params, "-Tag", args.tag])
            _log("hold: restarted MT5 because exposure was unknown")
            return 0

    _log(
        f"decide {action} now={now:%H:%M} weekend={weekend} "
        f"exposure={'?' if not exposure.known else f'{exposure.positions}p/{exposure.orders}o'}"
    )
    apply(action, params=args.params, tag=args.tag, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
