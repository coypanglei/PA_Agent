"""Live loop: on every closed M15 bar run Engine.on_bar_close; between bars keep
broker state in sync (fills, TP1 -> breakeven, closed trades)."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from pa_engine.config import ROOT, Params
from pa_engine.data.mt5_history import rates_to_df
from pa_engine.data.store import TF_MS, frame_from_df, load_spec, merge_save
from pa_engine.engine.core import Engine, EventLog
from pa_engine.engine.state_store import EngineState, append_jsonl
from pa_engine.exec.mt5_broker import Mt5Broker
from pa_engine.features.compute import compute_features
from pa_engine.notify.alerts import daily_digest, errors_alert, event_alert, recovered_alert, start_alert
from pa_engine.notify.pushplus import Notifier

logger = logging.getLogger(__name__)

LOG_DIR = ROOT / "logs" / "engine"
EVENTS = LOG_DIR / "events.jsonl"
TRADES = LOG_DIR / "trades.jsonl"
HEALTH = LOG_DIR / "health.json"
NOTIFY_STATE = LOG_DIR / "notify_state.json"
DIGEST_DELAY_MIN = 10
ERROR_ALERT_AT = 3


@dataclass
class LiveConfig:
    window_bars: int = 1500
    poll_s: float = 2.0
    magic_base: int = 20270000
    dry: bool = False
    store_bars: bool = True


def _now_ms() -> int:
    return int(time.time() * 1000)


class LiveRunner:
    def __init__(self, params: Params, cfg: LiveConfig, notifier: Notifier | None = None):
        import MetaTrader5 as mt5

        self.mt5 = mt5
        self.p = params
        self.cfg = cfg
        self.notifier = notifier if notifier is not None else Notifier()
        self.tf = params.timeframe
        self.tf_ms = TF_MS[self.tf]
        self.state = EngineState.load()
        self.spec = load_spec(params.symbol)
        self.broker = Mt5Broker(params, self.spec, self.state, magic_base=cfg.magic_base, dry=cfg.dry,
                                on_event=self._event, tf_ms=self.tf_ms)
        from pa_engine.llm.bundle import build_llm

        llm = build_llm(params)
        self.engine = Engine(params, self.broker, filters=llm.filters, tp1_hook=llm.tp1_hook,
                             log=EventLog(keep=False, sink=lambda e: self._event({"src": "engine", **e})))
        b = self.state.book
        self.engine.book.day, self.engine.book.realized_r, self.engine.book.consecutive_losses = (
            int(b["day"]), float(b["realized_r"]), int(b["consecutive_losses"]))
        self.errors = 0
        self.last_error: str | None = None

    def _event(self, e: dict) -> None:
        row = {"ts": _now_ms(), "params": self.p.version, "dry": self.cfg.dry, **e}
        append_jsonl(EVENTS, row)
        if e.get("kind") == "closed":
            append_jsonl(TRADES, row)
        if e.get("kind") not in ("dry_send",):
            logger.info("%s", json.dumps({k: v for k, v in e.items() if k != "trade"}, ensure_ascii=False, default=str))
        engine = getattr(self, "engine", None)
        msg = event_alert(row, day_r=engine.book.realized_r if engine is not None else None)
        if msg is not None:
            self.notifier.notify(msg)

    def _connect(self) -> None:
        if self.mt5.terminal_info() is None:
            if not self.mt5.initialize():
                raise RuntimeError(f"MT5 initialize failed: {self.mt5.last_error()}")
            self.mt5.symbol_select(self.p.symbol, True)
        info = self.mt5.terminal_info()
        if info is not None and not info.connected:
            raise RuntimeError("MT5 terminal is not connected to the trade server")

    def _equity(self) -> float | None:
        try:
            acct = self.mt5.account_info()
        except Exception:  # noqa: BLE001
            return None
        return float(acct.equity) if acct is not None else None

    def maybe_digest(self, now_ms: int | None = None) -> None:
        """Send the day's digest once per local day, DIGEST_DELAY_MIN after the session flat time."""
        sp = self.p.session
        if not sp.flat_at:
            return
        now_ms = _now_ms() if now_ms is None else now_ms
        tz_ms = int(sp.tz_offset_hours * 3_600_000)
        day = (now_ms + tz_ms) // 86_400_000
        hh, mm = (int(x) for x in sp.flat_at.split(":"))
        if ((now_ms + tz_ms) // 60_000) % 1440 < hh * 60 + mm + DIGEST_DELAY_MIN:
            return
        try:
            done = int(json.loads(NOTIFY_STATE.read_text(encoding="utf-8")).get("digest_day", 0))
        except (OSError, ValueError):
            done = 0
        if done >= day:
            return
        start = day * 86_400_000 - tz_ms
        rows = []
        try:
            with open(EVENTS, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if start <= int(row.get("ts", 0)) < start + 86_400_000:
                        rows.append(row)
        except OSError:
            pass
        label = time.strftime("%m-%d", time.gmtime((start + tz_ms) / 1000))
        msg = daily_digest(rows, day_label=label, equity=self._equity())
        if msg is not None:
            self.notifier.notify(msg)
        NOTIFY_STATE.parent.mkdir(parents=True, exist_ok=True)
        NOTIFY_STATE.write_text(json.dumps({"digest_day": day}), encoding="utf-8")

    def _bars(self):
        tf_const = getattr(self.mt5, f"TIMEFRAME_{self.tf}")
        rates = self.mt5.copy_rates_from_pos(self.p.symbol, tf_const, 0, self.cfg.window_bars + 1)
        df = rates_to_df(rates, self.spec.point)
        return df, frame_from_df(df.reset_index(drop=True), self.tf, tick=self.spec.tick_size)

    def step(self) -> bool:
        """One poll. Returns True when a new closed bar was processed."""
        self._connect()
        self.broker.sync(self.engine)
        df, bars = self._bars()
        if len(bars) < 300:
            raise RuntimeError(f"only {len(bars)} bars")
        last_ts = int(bars.ts[-1])
        if last_ts <= self.state.last_bar_ts:
            return False
        if self.cfg.store_bars:
            try:
                merge_save(df.tail(200), self.p.symbol, self.tf)
            except OSError as exc:
                logger.warning("bar store update failed: %s", exc)
        f = compute_features(bars, self.p.features, self.p.regime)
        i = len(bars) - 1
        self.broker.refresh()
        placed = self.engine.on_bar_close(bars, f, i)
        self.state.last_bar_ts = last_ts
        self.state.book = {"day": self.engine.book.day, "realized_r": self.engine.book.realized_r,
                           "consecutive_losses": self.engine.book.consecutive_losses}
        self.state.save()
        self._event({"kind": "bar", "bar_ts": last_ts, "regime": f.regime_name(i), "placed": [s.id for s in placed],
                     "pending": len(self.broker.pending()), "positions": len(self.broker.positions())})
        return True

    def write_health(self) -> None:
        HEALTH.parent.mkdir(parents=True, exist_ok=True)
        HEALTH.write_text(json.dumps({
            "ts": _now_ms(), "params": self.p.version, "dry": self.cfg.dry, "last_bar_ts": self.state.last_bar_ts,
            "open_trades": len(self.state.trades), "book": self.state.book, "errors": self.errors,
            "last_error": self.last_error,
        }, indent=1), encoding="utf-8")

    def run(self, *, once: bool = False) -> None:
        last_health = 0.0
        try:
            self._connect()
        except Exception:  # noqa: BLE001 - the loop below reports it
            pass
        self.notifier.notify(start_alert(self.p.version, self.cfg.dry, self._equity(), len(self.state.trades)))
        while True:
            try:
                self.step()
                if self.errors >= ERROR_ALERT_AT:
                    self.notifier.notify(recovered_alert(self.errors))
                self.errors = 0
            except Exception as exc:  # noqa: BLE001 - keep the loop alive, report via health
                self.errors += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("live step failed (%d in a row)", self.errors)
                if self.errors >= ERROR_ALERT_AT:
                    self.notifier.notify(errors_alert(self.errors, self.last_error))
                    try:
                        self.mt5.shutdown()
                    except Exception:  # noqa: BLE001
                        pass
            try:
                self.maybe_digest()
            except Exception:  # noqa: BLE001
                logger.exception("daily digest failed")
            if time.time() - last_health > 30:
                self.write_health()
                last_health = time.time()
            if once:
                self.write_health()
                self.notifier.flush()
                return
            time.sleep(self.cfg.poll_s)
