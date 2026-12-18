"""Classify trade-server results without depending on the MT5 package.

Unknown results must remain unresolved until broker state is reconciled.
"""
from typing import Literal

TradeResult = Literal[
    "accepted", "completed", "partial_terminal", "partial_pending",
    "rejected", "unknown",
]

# Explicit broker rejection whitelist. Other codes are not proof of rejection.
_DEFINITIVE_REJECTIONS = frozenset({
    10004, 10006, 10007, 10013, 10014, 10015, 10016, 10017,
    10018, 10019, 10020, 10021, 10022, 10024, 10026, 10027, 10030,
    10032, 10033, 10034, 10035, 10038, 10040, 10042, 10043, 10044,
})


def classify_trade_result(retcode: int | None, *, filling_mode: int | None = None) -> TradeResult:
    """Classify a retcode; RETURN (2) can leave a partial order active.

    For a partial result, every filling mode other than RETURN, including a
    missing mode, follows the existing broker's terminal-response rule.
    """
    if retcode == 10008:
        return "accepted"
    if retcode == 10009:
        return "completed"
    if retcode == 10010:
        return "partial_pending" if filling_mode == 2 else "partial_terminal"
    if retcode in _DEFINITIVE_REJECTIONS:
        return "rejected"
    return "unknown"


def is_definitive_rejection(retcode: int | None) -> bool:
    """Return whether a retcode is explicitly known to reject the request."""
    return classify_trade_result(retcode) == "rejected"
