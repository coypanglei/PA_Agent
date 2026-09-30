"""A-share K-line via Big QMT (xtquant-big-convert / xtdata RPC)."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from pa_agent.data.ashare_common import (
    PRESET_SYMBOLS,
    ashare_head_bar_live as _ashare_head_bar_live,
    normalize_ashare_symbol,
    rows_to_kline_bars as _rows_to_kline_bars,
)
from pa_agent.data.base import DataSource, DataSourceTransientError, KlineBar
from pa_agent.data.kline_adjust import get_kline_adjust
from pa_agent.data.qmt_symbol import (
    QMT_SUPPORTED_TIMEFRAMES,
    ashare_symbol_to_qmt_code,
    pa_adjust_to_dividend_type,
    pa_timeframe_to_qmt_period,
)
from pa_agent.data.refresh_policy import snapshot_cache_ttl_s

logger = logging.getLogger(__name__)

_CN_TZ = ZoneInfo("Asia/Shanghai")
_OHLCV_FIELDS = ["open", "high", "low", "close", "volume", "amount"]


def _import_xtdata() -> Any:
    from pa_agent.config.settings import load_settings
    from pa_agent.data.qmt_bootstrap import assert_big_convert_xtdata, ensure_xtquant_big_convert_on_path
    from pa_agent.data.qmt_client_config import apply_bigqmt_client_config

    ensure_xtquant_big_convert_on_path()
    try:
        settings = load_settings()
    except Exception:  # noqa: BLE001
        settings = None
    apply_bigqmt_client_config(settings, force=True)
    try:
        from xtquant import xtdata
    except ImportError as exc:
        raise DataSourceTransientError(
            "未安装 xtquant-big-convert。在项目目录执行: "
            "pip install -e \".[redis]\"（在 xtquant_big_convert 下），"
            "并配置 bigqmt_signal_trader_client_config.py、启动大 QMT RPC"
        ) from exc
    try:
        assert_big_convert_xtdata(xtdata)
    except RuntimeError as exc:
        raise DataSourceTransientError(str(exc)) from exc
    return xtdata


def qmt_stime_to_ts_ms(value: Any) -> int:
    """Parse QMT bar label (``YYYYMMDD`` or ``YYYYMMDDHHMMSS``) to epoch ms (Asia/Shanghai)."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    try:
        if len(digits) >= 14:
            dt = datetime.strptime(digits[:14], "%Y%m%d%H%M%S").replace(tzinfo=_CN_TZ)
        elif len(digits) >= 8:
            dt = datetime.strptime(digits[:8], "%Y%m%d").replace(tzinfo=_CN_TZ)
        else:
            return int(time.time() * 1000)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return int(time.time() * 1000)


def qmt_dataframe_to_rows_asc(df: Any) -> list[dict[str, Any]]:
    """Convert one xtdata OHLCV frame to ascending row dicts for PA."""
    import pandas as pd

    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return []

    work = df.copy()
    time_values: list[Any] = []
    if "stime" in work.columns:
        time_values = list(work["stime"])
    elif work.index is not None and len(work.index):
        time_values = list(work.index)
    else:
        return []

    rows: list[dict[str, Any]] = []
    for i, tval in enumerate(time_values):
        try:
            row_s = work.iloc[i]
        except Exception:
            continue
        o = float(row_s.get("open", 0) or 0)
        h = float(row_s.get("high", 0) or 0)
        lo = float(row_s.get("low", 0) or 0)
        c = float(row_s.get("close", 0) or 0)
        if o == 0 and h == 0 and lo == 0 and c == 0:
            continue
        vol = float(row_s.get("volume", 0) or 0)
        amt = float(row_s.get("amount", 0) or 0)
        rows.append(
            {
                "ts_open": qmt_stime_to_ts_ms(tval),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": vol,
                "amount": amt,
                "pct_chg": None,
            }
        )
    for j in range(1, len(rows)):
        prev_c = float(rows[j - 1]["close"])
        if prev_c > 0:
            rows[j]["pct_chg"] = (float(rows[j]["close"]) - prev_c) / prev_c * 100.0
    return rows


class QmtXtDataSource(DataSource):
    """Poll Big QMT xtdata for A-share history + intraday refresh."""

    def __init__(self) -> None:
        self._symbol: str = ""
        self._timeframe: str = ""
        self._qmt_code: str = ""
        self._qmt_period: str = ""
        self._connected: bool = False
        self._snap_cache_n: int = 0
        self._snap_cache_ts: float = 0.0
        self._snap_cache_bars: list[KlineBar] = []
        self._sub_seq: int | None = None
        self._download_thread: threading.Thread | None = None

    def connect(self) -> None:
        xtdata = _import_xtdata()
        try:
            xtdata.get_market_data_ex(
                field_list=["close"],
                stock_list=["000001.SZ"],
                period="1d",
                count=1,
                dividend_type="none",
            )
        except DataSourceTransientError:
            raise
        except Exception as exc:
            raise DataSourceTransientError(
                f"QMT 行情 RPC 不可用，请确认大 QMT 服务与客户端配置: {exc}"
            ) from exc
        self._connected = True
        logger.info("QmtXtDataSource connected")

    def disconnect(self) -> None:
        if self._sub_seq is not None:
            try:
                xtdata = _import_xtdata()
                unsub = getattr(xtdata, "unsubscribe_quote", None)
                if callable(unsub):
                    unsub(self._sub_seq)
            except Exception as exc:  # noqa: BLE001
                logger.debug("QMT unsubscribe_quote: %s", exc)
            self._sub_seq = None
        self._connected = False
        logger.info("QmtXtDataSource disconnected")

    def list_symbols(self) -> list[str]:
        return list(PRESET_SYMBOLS)

    def supported_timeframes(self) -> list[str]:
        return list(QMT_SUPPORTED_TIMEFRAMES)

    def subscribe(self, symbol: str, timeframe: str) -> None:
        if timeframe not in QMT_SUPPORTED_TIMEFRAMES:
            raise ValueError(
                f"Unsupported timeframe: {timeframe!r}. "
                f"Use one of {list(QMT_SUPPORTED_TIMEFRAMES)}"
            )
        code = normalize_ashare_symbol(symbol)
        if not code:
            raise ValueError("A股代码无效，请输入 6 位数字（如 600519）或指数 sh000300")
        qmt_code = ashare_symbol_to_qmt_code(code)
        period = pa_timeframe_to_qmt_period(timeframe)
        if code != self._symbol or timeframe != self._timeframe:
            self._snap_cache_bars = []
            self._snap_cache_n = 0
        self._symbol = code
        self._timeframe = timeframe
        self._qmt_code = qmt_code
        self._qmt_period = period
        self._start_history_download()
        self._start_quote_subscription()
        logger.info("QmtXtDataSource subscribed: %s %s (%s %s)", code, timeframe, qmt_code, period)

    def unsubscribe(self) -> None:
        if self._sub_seq is not None:
            try:
                xtdata = _import_xtdata()
                unsub = getattr(xtdata, "unsubscribe_quote", None)
                if callable(unsub):
                    unsub(self._sub_seq)
            except Exception as exc:  # noqa: BLE001
                logger.debug("QMT unsubscribe on unsubscribe(): %s", exc)
            self._sub_seq = None
        self._symbol = ""
        self._timeframe = ""
        self._qmt_code = ""
        self._qmt_period = ""
        self._snap_cache_bars = []
        self._snap_cache_n = 0
        logger.info("QmtXtDataSource unsubscribed")

    def latest_snapshot(self, n: int) -> list[KlineBar]:
        if not self._connected:
            raise DataSourceTransientError("QMT 数据源未连接")
        if not self._symbol or not self._timeframe or not self._qmt_code:
            raise DataSourceTransientError("QMT 未订阅品种/周期")

        now = time.monotonic()
        cache_ttl = snapshot_cache_ttl_s(self._timeframe, kind="qmt")
        if (
            self._snap_cache_bars
            and self._snap_cache_n == n
            and now - self._snap_cache_ts < cache_ttl
        ):
            return list(self._snap_cache_bars)

        fetch_n = max(n + 5, 30)
        dividend = pa_adjust_to_dividend_type(get_kline_adjust())
        try:
            xtdata = _import_xtdata()
            payload = xtdata.get_market_data_ex(
                field_list=_OHLCV_FIELDS,
                stock_list=[self._qmt_code],
                period=self._qmt_period,
                count=fetch_n,
                dividend_type=dividend,
                fill_data=True,
            )
        except DataSourceTransientError:
            raise
        except Exception as exc:
            logger.warning("QMT get_market_data_ex failed: %s", exc)
            raise DataSourceTransientError(f"QMT 拉取 K 线失败: {exc}") from exc

        df = (payload or {}).get(self._qmt_code)
        rows_asc = qmt_dataframe_to_rows_asc(df)
        if not rows_asc:
            self._try_download_history_sync()
            payload = xtdata.get_market_data_ex(
                field_list=_OHLCV_FIELDS,
                stock_list=[self._qmt_code],
                period=self._qmt_period,
                count=fetch_n,
                dividend_type=dividend,
                fill_data=True,
            )
            df = (payload or {}).get(self._qmt_code)
            rows_asc = qmt_dataframe_to_rows_asc(df)
        if not rows_asc:
            hint = ""
            if self._symbol in ("000300", "000016", "000905", "000852"):
                hint = "（沪深指数请用 000300.SH，勿用 .SZ）"
            raise DataSourceTransientError(
                f"QMT 未返回数据: {self._qmt_code} {self._qmt_period}{hint}。"
                f"请在大 QMT 下载该品种 {self._qmt_period} 历史后重试"
            )

        rows_newest = list(reversed(rows_asc[-fetch_n:]))
        for i, row in enumerate(rows_newest):
            row["closed"] = not (i == 0 and _ashare_head_bar_live(self._timeframe))

        bars = _rows_to_kline_bars(rows_newest, n)
        self._snap_cache_n = n
        self._snap_cache_ts = time.monotonic()
        self._snap_cache_bars = list(bars)
        return bars

    def _try_download_history_sync(self) -> None:
        """One-shot download when the first pull came back empty."""
        try:
            xtdata = _import_xtdata()
            dl = getattr(xtdata, "download_history_data", None)
            if not callable(dl):
                return
            dividend = pa_adjust_to_dividend_type(get_kline_adjust())
            logger.info("QMT sync download (empty pull): %s %s", self._qmt_code, self._qmt_period)
            dl(
                self._qmt_code,
                self._qmt_period,
                incrementally=True,
                dividend_type=dividend,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("QMT sync download failed: %s", exc)

    def _start_history_download(self) -> None:
        code = self._qmt_code
        period = self._qmt_period
        dividend = pa_adjust_to_dividend_type(get_kline_adjust())

        def _job() -> None:
            try:
                xtdata = _import_xtdata()
                dl = getattr(xtdata, "download_history_data", None)
                if not callable(dl):
                    return
                logger.info("QMT background download: %s %s (%s)", code, period, dividend)
                dl(code, period, incrementally=True, dividend_type=dividend)
            except Exception as exc:  # noqa: BLE001
                logger.warning("QMT history download failed for %s: %s", code, exc)

        if self._download_thread and self._download_thread.is_alive():
            return
        self._download_thread = threading.Thread(target=_job, name="qmt-history-dl", daemon=True)
        self._download_thread.start()

    def _start_quote_subscription(self) -> None:
        """Keep xtdata K-line subscription warm (bridge polls newest bar)."""
        if self._sub_seq is not None:
            try:
                xtdata = _import_xtdata()
                unsub = getattr(xtdata, "unsubscribe_quote", None)
                if callable(unsub):
                    unsub(self._sub_seq)
            except Exception:  # noqa: BLE001
                pass
            self._sub_seq = None

        code = self._qmt_code
        period = self._qmt_period
        dividend = pa_adjust_to_dividend_type(get_kline_adjust())

        def _job() -> None:
            try:
                xtdata = _import_xtdata()
                sub2 = getattr(xtdata, "subscribe_quote2", None)
                sub = sub2 or getattr(xtdata, "subscribe_quote", None)
                if not callable(sub):
                    return
                if sub2:
                    seq = sub2(
                        code,
                        period=period,
                        count=0,
                        dividend_type=dividend,
                        callback=lambda _d: None,
                    )
                else:
                    seq = sub(code, period=period, count=0, callback=lambda _d: None)
                self._sub_seq = int(seq) if seq is not None else None
            except Exception as exc:  # noqa: BLE001
                logger.debug("QMT subscribe_quote skipped: %s", exc)

        threading.Thread(target=_job, name="qmt-subscribe", daemon=True).start()
