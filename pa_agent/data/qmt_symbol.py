"""Map PA A-share symbols / timeframes to MiniQMT (xtdata) conventions."""
from __future__ import annotations

from pa_agent.data.ashare_common import is_index_symbol, normalize_ashare_symbol

# PA UI timeframe -> xtdata period
PA_TF_TO_QMT_PERIOD: dict[str, str] = {
    "1m": "1m",
    "3m": "3m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "1d": "1d",
    "1w": "1w",
    "1M": "1mon",
}

QMT_SUPPORTED_TIMEFRAMES: tuple[str, ...] = tuple(PA_TF_TO_QMT_PERIOD.keys())

# PA kline_adjust -> xtdata dividend_type
ADJUST_TO_DIVIDEND: dict[str, str] = {
    "qfq": "front",
    "hfq": "back",
    "none": "none",
}


def pa_timeframe_to_qmt_period(timeframe: str) -> str:
    key = (timeframe or "").strip()
    period = PA_TF_TO_QMT_PERIOD.get(key)
    if not period:
        raise ValueError(
            f"QMT 不支持周期 {timeframe!r}，可选: {list(QMT_SUPPORTED_TIMEFRAMES)}"
        )
    return period


def pa_adjust_to_dividend_type(adjust: str) -> str:
    key = str(adjust or "qfq").strip().lower()
    return ADJUST_TO_DIVIDEND.get(key, "front")


def ashare_symbol_to_qmt_code(symbol: str) -> str:
    """``600519`` / ``sh000300`` -> ``600519.SH`` / ``000300.SH``."""
    sym = normalize_ashare_symbol(symbol)
    if not sym:
        raise ValueError("A股代码无效，请输入 6 位数字（如 600519）或指数 sh000300")
    if sym.startswith("sh") and len(sym) >= 8:
        return f"{sym[2:8]}.SH"
    if sym.startswith("sz") and len(sym) >= 8:
        return f"{sym[2:8]}.SZ"
    if len(sym) != 6 or not sym.isdigit():
        raise ValueError(f"无法解析为 QMT 代码: {symbol!r}")
    if is_index_symbol(sym):
        if sym.startswith("399"):
            return f"{sym}.SZ"
        return f"{sym}.SH"
    if sym.startswith(("5", "6", "9")):
        return f"{sym}.SH"
    return f"{sym}.SZ"
