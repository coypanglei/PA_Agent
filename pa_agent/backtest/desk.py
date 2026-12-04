"""Local backtest desk. Binds to 127.0.0.1 and serves one page."""
from __future__ import annotations

import json
import logging
import threading
import traceback
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from pa_agent.backtest.history import decision_ms_local
from pa_agent.backtest.mt5_history import fetch_mt5_bars
from pa_agent.backtest.replay import (
    _tf_ms,
    collapse_plans,
    replay_plans,
    summarize,
    window_bars,
    window_exec_bars,
)
from pa_agent.backtest.sample import compare_bar_indices, sparse_bar_indices
from pa_agent.backtest.trade_records import load_trade_signals_from_csv
from pa_agent.config.paths import PROJECT_ROOT, SETTINGS_JSON_PATH
from pa_agent.config.settings import load_settings
from pa_agent.data.base import KlineBar

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"
PORT = 8765
STATIC = Path(__file__).resolve().parent / "static" / "desk.html"
OUT_DIR = PROJECT_ROOT / "backtests"

_lock = threading.Lock()
_state: dict = {
    "report": None,
    "status": "idle",
    "message": "",
    "error": "",
    "bars": [],
    "plans": [],
    "symbol": "XAUUSD",
    "timeframe": "15m",
    "clock_note": "",
    "exec_bars": [],
    "exec_timeframe": "5m",
}


def _settings_symbol_tf() -> tuple[str, str, str]:
    settings = load_settings(SETTINGS_JSON_PATH)
    symbol = (settings.mt5_execution.symbol or settings.general.last_symbol or "XAUUSD").strip()
    timeframe = (settings.general.last_timeframe or "15m").strip()
    terminal = settings.mt5_execution.terminal_path or ""
    return symbol, timeframe, terminal


def _csv_path(symbol: str, timeframe: str) -> Path:
    return PROJECT_ROOT / "trade_records" / f"{symbol}_{timeframe}.csv"


def _fetch_exec_bars(
    symbol: str,
    analysis_tf: str,
    start: datetime,
    end: datetime,
    terminal: str,
) -> tuple[list[KlineBar], str]:
    """Load 5m bars for fill/exit when analysis is on 15m."""
    if analysis_tf != "15m":
        return [], ""
    exec_tf = "5m"
    try:
        bars, note = fetch_mt5_bars(symbol, exec_tf, start, end, terminal_path=terminal)
    except RuntimeError as exc:
        logger.warning("5m execution bars unavailable: %s", exc)
        return [], str(exc)
    return bars, note


def fetch_bars_for_trade(trade: dict, timeframe: str) -> dict:
    """MT5 bars around one trade (decision → exit) for the modal zoom."""
    if timeframe not in ("15m", "5m", "1m"):
        raise ValueError("只支持 15m / 5m / 1m")
    symbol, _, terminal = _settings_symbol_tf()
    tf_ms = _tf_ms(timeframe)
    pad = {"1m": 90, "5m": 48, "15m": 24}[timeframe]
    pad_ms = pad * tf_ms
    stamps: list[int] = []
    for key in ("decision", "fill_t", "exit_t"):
        text = (trade.get(key) or "").strip()
        if not text:
            continue
        stamps.append(decision_ms_local(datetime.strptime(text, "%Y-%m-%d %H:%M")))
    if not stamps:
        raise ValueError("该笔没有时间字段")
    start_ms = min(stamps) - pad_ms
    end_ms = max(stamps) + pad_ms
    start = datetime.fromtimestamp(start_ms / 1000)
    end = datetime.fromtimestamp(end_ms / 1000)
    bars, note = fetch_mt5_bars(symbol, timeframe, start, end, terminal_path=terminal)
    chosen = [b for b in bars if start_ms <= int(b.ts_open) <= end_ms]
    if len(chosen) > 2000:
        chosen = chosen[-2000:]
    return {
        "ok": True,
        "symbol": symbol,
        "timeframe": timeframe,
        "note": note,
        "bars": [
            {
                "t": int(b.ts_open),
                "o": float(b.open),
                "h": float(b.high),
                "l": float(b.low),
                "c": float(b.close),
            }
            for b in chosen
        ],
    }


def _exec_note_suffix(exec_note: str) -> str:
    if not exec_note:
        return "成交/平仓按 5m K 线模拟"
    return f"成交/平仓按 5m K 线模拟（{exec_note}）"


def _pack(
    layer: str,
    title: str,
    raw: int,
    rows: list[dict],
    bars: list[KlineBar],
    timeframe: str,
    note: str,
    *,
    exec_bars_asc: list[KlineBar] | None = None,
) -> dict:
    summary = summarize(raw, rows)
    equity = summary.pop("equity")
    exec_raw = exec_bars_asc if exec_bars_asc is not None else list(_state.get("exec_bars") or [])
    out = {
        "ok": True,
        "layer": layer,
        "title": title,
        "symbol": _state["symbol"],
        "timeframe": timeframe,
        "clock_note": note,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": summary,
        "equity": equity,
        "bars": window_bars(bars, rows, timeframe),
        "trades": rows,
        "exec_timeframe": _state.get("exec_timeframe") or "",
    }
    if exec_raw:
        out["exec_bars"] = window_exec_bars(exec_raw, rows)
    return out


def run_replay() -> dict:
    symbol, timeframe, terminal = _settings_symbol_tf()
    csv_path = _csv_path(symbol, timeframe)
    if not csv_path.is_file():
        raise RuntimeError(f"找不到交易记录 {csv_path.name}")
    signals = load_trade_signals_from_csv(csv_path)
    if not signals:
        raise RuntimeError("记录里没有可成交的订单")
    start = signals[0].record_time - timedelta(days=5)
    end = signals[-1].record_time + timedelta(days=20)
    bars, note = fetch_mt5_bars(symbol, timeframe, start, end, terminal_path=terminal)
    exec_bars, exec_note = _fetch_exec_bars(symbol, timeframe, start, end, terminal)
    plans = collapse_plans(signals)
    rows = replay_plans(
        plans,
        bars,
        timeframe,
        exec_bars_asc=exec_bars or None,
    )
    if exec_bars:
        note = f"{note}；{_exec_note_suffix(exec_note)}"
    with _lock:
        _state["bars"] = bars
        _state["exec_bars"] = exec_bars
        _state["plans"] = plans
        _state["symbol"] = symbol
        _state["timeframe"] = timeframe
        _state["clock_note"] = note
    report = _pack(
        "replay",
        "第一层 · 成交回放",
        len(signals),
        rows,
        bars,
        timeframe,
        note,
    )
    _save(report)
    return report


def run_walk(layer: str, steps: int) -> dict:
    with _lock:
        bars: list[KlineBar] = list(_state["bars"])
        exec_bars: list[KlineBar] = list(_state.get("exec_bars") or [])
        plans = list(_state["plans"])
        symbol = _state["symbol"]
        timeframe = _state["timeframe"]
        note = _state["clock_note"]
    if not bars:
        run_replay()
        with _lock:
            bars = list(_state["bars"])
            exec_bars = list(_state.get("exec_bars") or [])
            plans = list(_state["plans"])
            symbol = _state["symbol"]
            timeframe = _state["timeframe"]
            note = _state["clock_note"]

    settings = load_settings(SETTINGS_JSON_PATH)
    warmup = int(settings.general.analysis_bar_count or 100)
    if layer == "compare":
        steps = max(1, min(12, int(steps)))
        indices = compare_bar_indices(plans, bars, timeframe, steps=steps, warmup=warmup)
        title = "第二层 · 对照"
        if not indices:
            raise RuntimeError("这些历史决策对不上已收盘 K 线，或前面的 K 线不够分析窗口")
    elif layer == "sample":
        steps = max(1, min(40, int(steps)))
        # Sample needs the long history, not only the replay window.
        start = datetime.fromtimestamp(bars[0].ts_open / 1000) - timedelta(days=400)
        end = datetime.now()
        _, _, terminal = _settings_symbol_tf()
        bars, note = fetch_mt5_bars(symbol, timeframe, start, end, terminal_path=terminal)
        exec_bars, exec_note = _fetch_exec_bars(symbol, timeframe, start, end, terminal)
        if exec_bars:
            note = f"{note}；{_exec_note_suffix(exec_note)}"
        with _lock:
            _state["bars"] = bars
            _state["exec_bars"] = exec_bars
            _state["clock_note"] = note
        indices = sparse_bar_indices(bars, timeframe, steps=steps, warmup=warmup, holdout_days=28)
        title = "第三层 · 抽样"
        if not indices:
            raise RuntimeError("历史太短，抽不出留出最近 28 天之后的决策点")
    else:
        raise RuntimeError(f"未知层级 {layer}")

    from pa_agent.backtest.walk import walk_indices

    def _progress(done: int, total: int, when: str) -> None:
        with _lock:
            _state["message"] = f"{title} {done}/{total} · {when}"

    rows = walk_indices(
        bars,
        indices,
        symbol=symbol,
        timeframe=timeframe,
        settings=settings,
        on_progress=_progress,
        exec_bars_asc=exec_bars or None,
    )
    report = _pack(layer, title, len(indices), rows, bars, timeframe, note)
    report["steps"] = len(indices)
    _save(report)
    return report


def _save(report: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    with _lock:
        _state["report"] = report


def _safe_report_path(name: str) -> Path:
    base = Path(str(name or "").strip()).name
    if not base or not base.endswith(".json") or ".." in base:
        raise ValueError(f"无效报告名 {name!r}")
    path = OUT_DIR / base
    if not path.is_file():
        raise FileNotFoundError(f"找不到 {base}")
    return path


def list_saved_reports() -> list[dict]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    for path in sorted(OUT_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        items.append(
            {
                "file": path.name,
                "title": data.get("title") or path.stem,
                "layer": data.get("layer") or "",
                "generated_at": data.get("generated_at") or "",
            }
        )
    return items


def load_report_file(name: str) -> dict:
    path = _safe_report_path(name)
    report = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or "trades" not in report:
        raise ValueError(f"{path.name} 不是有效的回测报告")
    _save(report)
    return report


def _read_json(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    try:
        data = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            if not STATIC.is_file():
                self._send(500, b"desk.html missing", "text/plain; charset=utf-8")
                return
            self._send(200, STATIC.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/report":
            with _lock:
                report = _state["report"]
                status = _state["status"]
                message = _state["message"]
                error = _state["error"]
            self._json(200, {"status": status, "message": message, "error": error, "report": report})
            return
        if path == "/api/reports":
            try:
                items = list_saved_reports()
            except OSError as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            self._json(200, {"ok": True, "reports": items})
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/replay":
            self._start("replay", lambda: run_replay())
            return
        if path == "/api/walk":
            body = _read_json(self)
            layer = str(body.get("layer") or "")
            try:
                steps = int(body.get("steps") or 0)
            except (TypeError, ValueError):
                steps = 0
            if layer not in ("compare", "sample") or steps <= 0:
                self._json(400, {"ok": False, "error": "需要 layer 和 steps"})
                return
            self._start(layer, lambda: run_walk(layer, steps))
            return
        if path == "/api/trade-bars":
            body = _read_json(self)
            tf = str(body.get("timeframe") or "").strip()
            trade = body.get("trade")
            if tf not in ("15m", "5m", "1m") or not isinstance(trade, dict):
                self._json(400, {"ok": False, "error": "需要 timeframe=15m|5m|1m 与 trade 对象"})
                return
            try:
                payload = fetch_bars_for_trade(trade, tf)
            except (ValueError, RuntimeError) as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            self._json(200, payload)
            return
        if path == "/api/load":
            body = _read_json(self)
            name = str(body.get("file") or "")
            if not name:
                self._json(400, {"ok": False, "error": "需要 file"})
                return
            try:
                report = load_report_file(name)
            except (ValueError, FileNotFoundError) as exc:
                self._json(400, {"ok": False, "error": str(exc)})
                return
            except OSError as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            with _lock:
                _state["status"] = "done"
                _state["message"] = report.get("title") or name
                _state["error"] = ""
            self._json(200, {"ok": True, "report": report})
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def _start(self, name: str, fn) -> None:
        with _lock:
            if _state["status"] == "running":
                self._json(409, {"ok": False, "error": _state["message"] or "已有任务在跑"})
                return
            _state["status"] = "running"
            _state["message"] = "正在准备"
            _state["error"] = ""

        def _run() -> None:
            try:
                report = fn()
                with _lock:
                    _state["report"] = report
                    _state["status"] = "done"
                    _state["message"] = report.get("title") or name
                    _state["error"] = ""
            except Exception as exc:  # noqa: BLE001
                logger.error("backtest desk failed\n%s", traceback.format_exc())
                with _lock:
                    _state["status"] = "error"
                    _state["error"] = str(exc)
                    _state["message"] = ""

        threading.Thread(target=_run, name=f"backtest-{name}", daemon=True).start()
        self._json(202, {"ok": True})


def serve(start_replay: bool = True, *, preload_report: str = "") -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "desk.url").write_text(f"http://{HOST}:{PORT}/\n", encoding="utf-8")
    if preload_report:
        try:
            report = load_report_file(preload_report)
            with _lock:
                _state["status"] = "done"
                _state["message"] = report.get("title") or preload_report
        except Exception as exc:  # noqa: BLE001
            logger.warning("preload report failed: %s", exc)
    elif start_replay:
        with _lock:
            _state["status"] = "running"
            _state["message"] = "正在从 MT5 取数并回放"

        def _boot() -> None:
            try:
                report = run_replay()
                with _lock:
                    _state["report"] = report
                    _state["status"] = "done"
                    _state["message"] = report.get("title") or ""
            except Exception as exc:  # noqa: BLE001
                logger.error("initial replay failed\n%s", traceback.format_exc())
                with _lock:
                    _state["status"] = "error"
                    _state["error"] = str(exc)

        threading.Thread(target=_boot, name="backtest-boot", daemon=True).start()

    httpd = ThreadingHTTPServer((HOST, PORT), _Handler)
    logger.info("backtest desk http://%s:%s/", HOST, PORT)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        return


def main(argv: list[str] | None = None) -> int:
    import argparse
    import webbrowser

    parser = argparse.ArgumentParser(description="PA backtest desk")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--no-replay", action="store_true", help="启动时不自动跑第一层回放")
    parser.add_argument("--report", default="", help="启动时载入 backtests 下的 JSON，如 report-day-20261014.json")
    args = parser.parse_args(argv)
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(f"http://{HOST}:{PORT}/")).start()
    try:
        serve(start_replay=not args.no_replay, preload_report=args.report.strip())
    except OSError as exc:
        # Port already taken: the desk is already up.
        if getattr(exc, "winerror", None) == 10048 or exc.errno in (98, 48, 10048):
            if not args.no_open:
                webbrowser.open(f"http://{HOST}:{PORT}/")
            return 0
        raise
    return 0
