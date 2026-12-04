"""Detect open PA exposure on a symbol (position / plan / pending)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from pa_agent.mt5_bridge.ipc_lock import Mt5IpcLockTimeout, mt5_ipc_lock
from pa_agent.mt5_bridge.plans_store import list_plans
from pa_agent.mt5_bridge.session import Mt5Session

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PaExposureSnapshot:
    has_exposure: bool
    positions: int = 0
    pending_orders: int = 0
    open_plans: int = 0
    reason: str = ""

    def summary(self) -> str:
        if not self.has_exposure:
            return ""
        parts = []
        if self.positions:
            parts.append(f"持仓={self.positions}")
        if self.pending_orders:
            parts.append(f"挂单={self.pending_orders}")
        if self.open_plans:
            parts.append(f"计划={self.open_plans}")
        detail = " ".join(parts) or self.reason
        return f"PA 敞口（{detail}）"


def _magic_filter(settings, root_settings) -> list[int]:
    from pa_agent.mt5_bridge.magic_registry import all_pa_magic_numbers

    if root_settings is not None:
        return all_pa_magic_numbers(root_settings)
    return [int(getattr(settings, "magic_number", 20260410))]


def snapshot_pa_exposure(
    settings,
    *,
    symbol: str | None = None,
    root_settings=None,
) -> PaExposureSnapshot:
    """Return whether PA still has live risk on *symbol* (best effort, no raise)."""
    if settings is None or not getattr(settings, "enabled", False):
        return PaExposureSnapshot(False)

    sym = str(symbol or getattr(settings, "symbol", "XAUUSD") or "XAUUSD")
    magics = _magic_filter(settings, root_settings)
    plans_for_sym = [p for p in list_plans() if (p.symbol or "").strip() == sym]

    try:
        with mt5_ipc_lock(timeout_s=8.0):
            sess = Mt5Session(terminal_path=getattr(settings, "terminal_path", ""))
            sess.connect()
            try:
                import MetaTrader5 as mt5  # type: ignore[import]

                magic_set = set(int(m) for m in magics)
                pos_n = 0
                for p in mt5.positions_get(symbol=sym) or ():
                    if int(p.magic) in magic_set:
                        pos_n += 1
                pend_n = 0
                for o in mt5.orders_get(symbol=sym) or ():
                    if int(o.magic) in magic_set:
                        pend_n += 1
            finally:
                sess.disconnect()
    except Mt5IpcLockTimeout:
        logger.debug("PA exposure check: MT5 IPC busy")
        if plans_for_sym:
            return PaExposureSnapshot(
                True,
                open_plans=len(plans_for_sym),
                reason="mt5_ipc_busy (open_plans on disk)",
            )
        return PaExposureSnapshot(False, reason="mt5_ipc_busy")
    except Exception as exc:  # noqa: BLE001
        logger.debug("PA exposure check failed: %s", exc)
        if plans_for_sym:
            return PaExposureSnapshot(
                True,
                open_plans=len(plans_for_sym),
                reason=str(exc),
            )
        return PaExposureSnapshot(False, reason=str(exc))

    plan_n = len(plans_for_sym)
    has = pos_n > 0 or pend_n > 0 or plan_n > 0
    return PaExposureSnapshot(
        has,
        positions=pos_n,
        pending_orders=pend_n,
        open_plans=plan_n,
    )


def should_skip_headless_analysis(
    settings,
    *,
    symbol: str | None = None,
    root_settings=None,
) -> PaExposureSnapshot:
    """Skip costly LLM only when PA has a live **position** (serve trails).

    Pending limits (+ plan json on disk) still run Stage1/2 so the model can
    keep/cancel/revise the resting order.
    """
    snap = snapshot_pa_exposure(settings, symbol=symbol, root_settings=root_settings)
    skip = snap.positions > 0
    if not skip:
        return PaExposureSnapshot(
            False,
            positions=snap.positions,
            pending_orders=snap.pending_orders,
            open_plans=snap.open_plans,
            reason=snap.reason,
        )
    return PaExposureSnapshot(
        True,
        positions=snap.positions,
        pending_orders=snap.pending_orders,
        open_plans=snap.open_plans,
        reason=snap.reason,
    )