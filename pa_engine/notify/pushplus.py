"""PushPlus channel: non-blocking, deduplicated by key, capped per day.

Token lookup: env PA_ENGINE_PUSHPLUS_TOKEN, env PUSHPLUS_TOKEN, then the
``pushplus`` section of config/settings.json (only when enabled).
"""
from __future__ import annotations

import html
import json
import logging
import os
import queue
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from pa_engine.config import ROOT

logger = logging.getLogger(__name__)

PUSH_URL = "https://www.pushplus.plus/send"
NOTIFY_LOG = ROOT / "logs" / "engine" / "notify.jsonl"
SETTINGS_JSON = ROOT / "config" / "settings.json"


@dataclass
class Message:
    level: str  # P0 = act now, P1 = trade event, P2 = digest
    title: str
    lines: list[str] = field(default_factory=list)
    key: str | None = None
    cooldown_s: float | None = None


def resolve_token() -> str:
    for name in ("PA_ENGINE_PUSHPLUS_TOKEN", "PUSHPLUS_TOKEN"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    try:
        cfg = json.loads(SETTINGS_JSON.read_text(encoding="utf-8")).get("pushplus") or {}
    except (OSError, ValueError):
        return ""
    return str(cfg.get("token") or "").strip() if cfg.get("enabled") else ""


def pushplus_send(token: str, title: str, content: str, timeout: float = 10.0) -> bool:
    body = json.dumps({"token": token, "title": title, "content": content, "template": "html"}).encode("utf-8")
    # Retry transient TLS/network failures without exposing the token over HTTP.
    res = None
    for url in (PUSH_URL, PUSH_URL):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as exc:  # noqa: BLE001 - network errors must never reach the trading loop
            logger.warning("pushplus send failed via %s: %s", url.split("://")[0], exc)
    if res is None:
        return False
    if res.get("code") != 200:
        logger.warning("pushplus rejected: %s", res.get("msg"))
        return False
    return True


def render_html(msg: Message, now: float) -> str:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
    rows = [html.escape(line) for line in msg.lines] + [f"<small>{stamp}</small>"]
    return "<br>".join(rows)


class Notifier:
    def __init__(
        self,
        send: Callable[[str, str], bool] | None = None,
        *,
        token: str | None = None,
        prefix: str = "PA引擎",
        cooldown_s: float = 1800.0,
        daily_cap: int = 80,
        async_send: bool = True,
        retry_waits: tuple[float, ...] = (5.0, 20.0, 60.0),
        log_path=NOTIFY_LOG,
        clock: Callable[[], float] = time.time,
    ):
        self.retry_waits = retry_waits
        if send is None:
            tok = resolve_token() if token is None else token
            send = (lambda title, content: pushplus_send(tok, title, content)) if tok else None
        self._send = send
        self.enabled = send is not None
        self.prefix = prefix
        self.cooldown_s = cooldown_s
        self.daily_cap = daily_cap
        self.log_path = log_path
        self.clock = clock
        self._last: dict[str, float] = {}
        self._day = ""
        self._count = 0
        self._q: queue.Queue | None = None
        if async_send and self.enabled:
            self._q = queue.Queue()
            threading.Thread(target=self._worker, name="pushplus", daemon=True).start()

    def notify(self, msg: Message) -> bool:
        """Queue ``msg``; returns False when disabled, deduplicated or over the daily cap."""
        if not self.enabled:
            return False
        try:
            from pa_engine.live.market_hours import is_weekend_closed

            if is_weekend_closed(int(self.clock() * 1000)):
                return False
        except Exception:  # noqa: BLE001 - never block trading on a hours helper failure
            pass
        now = self.clock()
        if msg.key:
            cd = self.cooldown_s if msg.cooldown_s is None else msg.cooldown_s
            if now - self._last.get(msg.key, -1e18) < cd:
                return False
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        if day != self._day:
            self._day, self._count = day, 0
        if msg.level != "P0" and self._count >= self.daily_cap:
            return False
        if msg.key:
            self._last[msg.key] = now
        if msg.level != "P0":
            self._count += 1
        item = (f"[{self.prefix}][{msg.level}] {msg.title}", render_html(msg, now), msg)
        if self._q is not None:
            self._q.put(item)
        else:
            self._deliver(*item)
        return True

    def flush(self, timeout: float = 30.0) -> None:
        if self._q is None:
            return
        end = time.time() + timeout
        while self._q.unfinished_tasks and time.time() < end:
            time.sleep(0.05)

    def _worker(self) -> None:
        assert self._q is not None
        while True:
            item = self._q.get()
            try:
                self._deliver(*item)
            finally:
                self._q.task_done()

    def _deliver(self, title: str, content: str, msg: Message) -> None:
        ok = self._send(title, content)
        for wait in self.retry_waits:
            if ok:
                break
            time.sleep(wait)
            ok = self._send(title, content)
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": int(time.time() * 1000), "ok": ok, "level": msg.level, "title": msg.title,
                                     "lines": msg.lines, "key": msg.key}, ensure_ascii=False) + "\n")
        except OSError:
            pass
