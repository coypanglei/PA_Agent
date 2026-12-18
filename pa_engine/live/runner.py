"""Live loop: on every closed M15 bar run Engine.on_bar_close; between bars keep
broker state in sync (fills, TP1 -> breakeven, closed trades)."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from pa_engine.config import ROOT, Params
from pa_engine.data.mt5_history import rates_to_df
from pa_engine.data.store import TF_MS, frame_from_df, load_df, load_spec
from pa_engine.data.sync import sync_bars
from pa_engine.engine.core import Engine, EventLog
from pa_engine.engine.state_store import EngineState, append_jsonl
from pa_engine.exec.mt5_broker import Mt5Broker
from pa_engine.features.compute import compute_features
from pa_engine.live.market_hours import is_weekend_closed
from pa_engine.notify.alerts import (daily_digest, data_gap_alert, errors_alert, event_alert, recovered_alert,
                                     start_alert)
from pa_engine.notify.pushplus import Notifier

logger = logging.getLogger(__name__)

LOG_DIR = ROOT / "logs" / "engine"

# ~25 weeks of M15 bars: enough for EMA20 plus the 4-week slope shift.
MIN_HTF_BARS = 16_800
EVENTS = LOG_DIR / "events.jsonl"
TRADES = LOG_DIR / "trades.jsonl"
HEALTH = LOG_DIR / "health.json"
NOTIFY_STATE = LOG_DIR / "notify_state.json"
DIGEST_DELAY_MIN = 10
ERROR_ALERT_AT = 3


def instance_paths(tag: str) -> dict:
    """Per-instance files so two engines can run side by side without collision."""
    if not tag:
        return {"events": EVENTS, "trades": TRADES, "health": HEALTH, "notify": NOTIFY_STATE,
                "state": ROOT / "data" / "engine_state.json"}
    d = ROOT / "logs" / "engine" / tag
    return {"events": d / "events.jsonl", "trades": d / "trades.jsonl", "health": d / "health.json",
            "notify": d / "notify_state.json", "state": ROOT / "data" / f"engine_state_{tag}.json"}


@dataclass
class LiveConfig:
    # Weekly EMA20 slope needs >= 20 completed weeks (~25 weeks for the 4-week shift).
    # 1500 M15 bars is only ~6 weeks, which left the weekly gate NaN and therefore
    # silently DISABLED in live while the backtest had it ON. 30000 bars (~69 weeks)
    # reproduces the full-history slope to 1e-5 at ~0.6s per step.
    window_bars: int = 30000
    seed_from_store: bool = True  # stitch local parquet history under the MT5 window
    poll_s: float = 2.0
    magic_base: int = 20270000
    dry: bool = False
    store_bars: bool = True  # keep the parquet store gap-free from MT5 (insert-only)
    store_m1_every_s: float = 3600.0
    tag: str = ""  # instance tag: isolates magic base, state file and logs ("v015", "v026", ...)
    magic_offset: int = 0  # added to magic_base so two instances never touch each other's orders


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
        self.paths = instance_paths(cfg.tag)
        self.state = EngineState.load(self.paths["state"])
        self.spec = load_spec(params.symbol)
        self.broker = Mt5Broker(params, self.spec, self.state, magic_base=cfg.magic_base + cfg.magic_offset,
                                tag=cfg.tag, dry=cfg.dry, on_event=self._event, tf_ms=self.tf_ms)
        from pa_engine.llm.bundle import build_llm

        llm = build_llm(params)
        self.engine = Engine(params, self.broker, filters=llm.filters, tp1_hook=llm.tp1_hook,
                             log=EventLog(keep=False, sink=lambda e: self._event({"src": "engine", **e})))
        b = self.state.book
        self.engine.book.day, self.engine.book.realized_r, self.engine.book.consecutive_losses = (
            int(b["day"]), float(b["realized_r"]), int(b["consecutive_losses"]))
        self.errors = 0
        self.last_error: str | None = None
        self.last_success_ts: int | None = None
        self._prepared_bars = None
        self._prepared_features = None
        self._m1_synced = 0.0

    def sync_store(self, *, full: bool = False) -> None:
        """Insert missing M15 (and, at most every ``store_m1_every_s``, M1) bars from MT5 into the store."""
        tfs = [self.tf]
        if full or time.time() - self._m1_synced >= self.cfg.store_m1_every_s:
            tfs.append("M1")
        for tf in tfs:
            try:
                res = sync_bars(self.mt5, self.p.symbol, tf, self.spec, full=full)
            except Exception as exc:  # noqa: BLE001 - a store problem must not stop trading
                logger.warning("bar store sync %s failed: %s", tf, exc)
                continue
            if tf == "M1":
                self._m1_synced = time.time()
            if res["added"] and full:
                self._event({"kind": "bars_synced", "tf": tf, "added": res["added"],
                             "first": res.get("first"), "last": res.get("last")})
            if res["gap_lost"] and not is_weekend_closed():
                self.notifier.notify(data_gap_alert(tf))

    def _event(self, e: dict) -> None:
        row = {"ts": _now_ms(), "params": self.p.version, "dry": self.cfg.dry, **e}
        append_jsonl(self.paths["events"], row)
        if e.get("kind") == "closed":
            append_jsonl(self.paths["trades"], row)
        if e.get("kind") not in ("dry_send",):
            logger.info("%s", json.dumps({k: v for k, v in e.items() if k != "trade"}, ensure_ascii=False, default=str))
        if is_weekend_closed(int(row.get("ts") or _now_ms())):
            return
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
        if info is None:
            raise RuntimeError("MT5 terminal information unavailable after initialize")
        if not info.connected:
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
        if is_weekend_closed(now_ms):
            return
        tz_ms = int(sp.tz_offset_hours * 3_600_000)
        day = (now_ms + tz_ms) // 86_400_000
        hh, mm = (int(x) for x in sp.flat_at.split(":"))
        if ((now_ms + tz_ms) // 60_000) % 1440 < hh * 60 + mm + DIGEST_DELAY_MIN:
            return
        try:
            done = int(json.loads(self.paths["notify"].read_text(encoding="utf-8")).get("digest_day", 0))
        except (OSError, ValueError):
            done = 0
        if done >= day:
            return
        start = day * 86_400_000 - tz_ms
        rows = []
        try:
            with open(self.paths["events"], encoding="utf-8") as fh:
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
        self.paths["notify"].parent.mkdir(parents=True, exist_ok=True)
        self.paths["notify"].write_text(json.dumps({"digest_day": day}), encoding="utf-8")

    def _bars(self):
        """Recent bars from MT5, back-filled with the local parquet history.

        The weekly gate needs ~25 weeks of bars. MT5 only keeps what the terminal
        has downloaded (and `maxbars` may cap it), so the live window is stitched
        onto the local store to give the gate the same history the backtest sees.
        """
        tf_const = getattr(self.mt5, f"TIMEFRAME_{self.tf}")
        want = self.cfg.window_bars + 1
        rates = self.mt5.copy_rates_from_pos(self.p.symbol, tf_const, 0, want)
        df = rates_to_df(rates, self.spec.point)
        if self.cfg.seed_from_store and len(df):
            try:
                hist = load_df(self.p.symbol, self.tf)
            except Exception:  # noqa: BLE001 - a missing store just means no seed
                hist = None
            if hist is not None and len(hist):
                first = int(df["ts"].iloc[0])
                older = hist.loc[hist["ts"] < first, list(df.columns)]
                if len(older):
                    df = pd.concat([older, df], ignore_index=True)
                    df = df.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)
        df = df.tail(want).reset_index(drop=True)
        return df, frame_from_df(df, self.tf, tick=self.spec.tick_size)

    def _latest_closed_ts(self) -> int:
        """Probe only the last closed and forming bars using the store UTC conversion."""
        tf_const = getattr(self.mt5, f"TIMEFRAME_{self.tf}")
        rates = self.mt5.copy_rates_from_pos(self.p.symbol, tf_const, 0, 2)
        df = rates_to_df(rates, self.spec.point)
        if not len(df):
            raise RuntimeError("MT5 closed bar probe returned no bars")
        return int(df["ts"].iloc[-1])

    def _recover_clock_actions(self, now_ms: int) -> None:
        """Apply overdue exits without scanning or replaying historical entries."""
        sp = self.p.session
        flat_ts = None
        if sp.flat_at:
            hh, mm = (int(x) for x in sp.flat_at.split(":"))
            offset = int(sp.tz_offset_hours * 3_600_000)
            local_now = now_ms + offset
            flat_ts = (local_now // 86_400_000) * 86_400_000 + (hh * 60 + mm) * 60_000 - offset
            if flat_ts > now_ms:
                flat_ts -= 86_400_000
        for sig in list(self.broker.pending()):
            if flat_ts is not None and sig.ts < flat_ts <= now_ms:
                self.broker.cancel(sig.id, "session_flat")
            elif sig.expires_ts <= now_ms:
                self.broker.cancel(sig.id, "expired")
        for pos in list(self.broker.positions()):
            if flat_ts is not None and pos.fill_ts < flat_ts <= now_ms:
                self.broker.close_position(pos.id, "session_flat")
            elif (self.p.exits.max_bars_in_trade
                  and (now_ms - pos.fill_ts) // self.tf_ms - 1 >= self.p.exits.max_bars_in_trade):
                self.broker.close_position(pos.id, "time_stop")

    def step(self) -> bool:
        """One poll. Returns True when a new closed bar was processed."""
        self._connect()
        try:
            latest_ts = self._latest_closed_ts()
            bars = self._prepared_bars
            probe_regressed = bars is not None and latest_ts < int(bars.ts[-1])
            # The first poll warms ATR even when the persisted bar was already handled.
            if bars is None or latest_ts > int(bars.ts[-1]):
                _, bars = self._bars()
                if len(bars) and int(bars.ts[-1]) < latest_ts:
                    raise RuntimeError("MT5 history window is behind the closed bar probe")
                self._prepare_features(bars)
        except Exception:
            # Market-data failures must not suspend management of existing exposure.
            # Broker keeps its last valid ATR snapshot, or its conservative fallback.
            try:
                self.broker.sync(self.engine)
                self._recover_clock_actions(_now_ms())
            except Exception:
                logger.exception("exposure management also failed during market-data failure")
            raise
        f = self._prepared_features
        self.broker.sync(self.engine)
        now_ms = _now_ms()
        self._recover_clock_actions(now_ms)
        last_ts = int(bars.ts[-1])
        if probe_regressed:
            raise RuntimeError(f"MT5 closed bar probe regressed: {latest_ts} < {last_ts}")
        age_ms = now_ms - (last_ts + self.tf_ms)
        # Allow one full period after close, then block obsolete entry signals.
        # Keep broker reconciliation above active while the market feed is stale.
        if age_ms < 0 or age_ms > self.tf_ms:
            raise RuntimeError(f"stale or future closed bar: bar_ts={last_ts}, age_ms={age_ms}")
        if last_ts <= self.state.last_bar_ts:
            return False
        i = len(bars) - 1
        self.broker.refresh()
        placed = self.engine.on_bar_close(bars, f, i)
        self.state.last_bar_ts = last_ts
        self.state.book = {"day": self.engine.book.day, "realized_r": self.engine.book.realized_r,
                           "consecutive_losses": self.engine.book.consecutive_losses}
        self.state.save()
        self._event({"kind": "bar", "bar_ts": last_ts, "regime": f.regime_name(i), "placed": [s.id for s in placed],
                     "pending": len(self.broker.pending()), "positions": len(self.broker.positions())})
        if self.cfg.store_bars:
            self.sync_store()  # after the orders: storing (M1 hourly) takes a few seconds
        return True

    def _prepare_features(self, bars) -> None:
        """Preserve the full-history warmup and publish closed-bar ATR before sync."""
        if len(bars) < 300:
            raise RuntimeError(f"only {len(bars)} bars")
        if self.p.big_cycle.htf_enabled and len(bars) < MIN_HTF_BARS:
            # The weekly gate silently passes when its slope is NaN, so a short
            # window would run the strategy with the gate OFF while the backtest
            # has it ON. Fail loudly instead of diverging silently.
            raise RuntimeError(
                f"weekly gate needs >= {MIN_HTF_BARS} bars for a causal EMA20 slope, got {len(bars)}")
        f = compute_features(bars, self.p.features, self.p.regime)
        self.broker.set_features(bars, f)
        self._prepared_bars = bars
        self._prepared_features = f

    def write_health(self) -> None:
        h = self.paths["health"]
        h.parent.mkdir(parents=True, exist_ok=True)
        h.write_text(json.dumps({
            "ts": _now_ms(), "params": self.p.version, "dry": self.cfg.dry, "tag": self.cfg.tag,
            "last_bar_ts": self.state.last_bar_ts,
            "open_trades": len(self.state.trades), "book": self.state.book, "errors": self.errors,
            "last_error": self.last_error, "last_success_ts": self.last_success_ts,
        }, indent=1), encoding="utf-8")

    def run(self, *, once: bool = False) -> None:
        last_health = 0.0
        if is_weekend_closed():
            # Exit cleanly (no STOPPED flag) so weekend pushes/trading stop, and the
            # watchdog can bring us back after Sunday 23:00 UTC.
            self.last_error = "weekend_closed"
            logger.info("XAUUSD weekend close; live instance tag=%s exiting", self.cfg.tag or "-")
            self.write_health()
            return
        try:
            self._connect()
            if self.cfg.store_bars:
                self.sync_store(full=True)
        except Exception:  # noqa: BLE001 - the loop below reports it
            pass
        self.notifier.notify(start_alert(self.p.version, self.cfg.dry, self._equity(), len(self.state.trades)))
        while True:
            if is_weekend_closed():
                self.last_error = "weekend_closed"
                logger.info("XAUUSD weekend close; live instance tag=%s exiting", self.cfg.tag or "-")
                self.write_health()
                self.notifier.flush()
                return
            try:
                self.step()
                if self.errors >= ERROR_ALERT_AT:
                    self.notifier.notify(recovered_alert(self.errors))
                self.errors = 0
                self.last_error = None
                self.last_success_ts = _now_ms()
            except Exception as exc:  # noqa: BLE001 - keep the loop alive, report via health
                self.errors += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("live step failed (%d in a row)", self.errors)
                if self.errors >= ERROR_ALERT_AT and not is_weekend_closed():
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
