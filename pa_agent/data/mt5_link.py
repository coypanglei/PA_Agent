"""Shared MT5 initialize/reconnect helpers (used by chart data + execution bridge)."""
from __future__ import annotations

import logging
from typing import Any, Callable, TypeVar

from pa_agent.mt5_bridge.ipc_lock import Mt5IpcLockTimeout, mt5_ipc_lock

logger = logging.getLogger(__name__)

T = TypeVar("T")

_IPC_ERROR_CODES = frozenset({-10004, -10005})


def _last_error_code() -> int | None:
    try:
        import MetaTrader5 as mt5  # type: ignore[import]

        err = mt5.last_error()
        if err and isinstance(err, (tuple, list)) and err:
            return int(err[0])
    except Exception:  # noqa: BLE001
        return None
    return None


class Mt5Link:
    """One MetaTrader5 Python session in this OS process."""

    def __init__(self, *, terminal_path: str = "") -> None:
        self._terminal_path = (terminal_path or "").strip()
        self._live = False

    def ensure(self, *, force_reinit: bool = False) -> None:
        import MetaTrader5 as mt5  # type: ignore[import]

        if force_reinit and self._live:
            try:
                mt5.shutdown()
            except Exception as exc:  # noqa: BLE001
                logger.debug("MT5 shutdown before re-init: %s", exc)
            self._live = False

        if self._live:
            info = mt5.terminal_info()
            if info is not None and getattr(info, "connected", False):
                return
            self._live = False

        path = self._terminal_path
        ok = mt5.initialize(path=path) if path else mt5.initialize()
        if not ok:
            raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
        self._live = True

    def shutdown(self) -> None:
        if not self._live:
            return
        import MetaTrader5 as mt5  # type: ignore[import]

        try:
            mt5.shutdown()
        except Exception as exc:  # noqa: BLE001
            logger.debug("MT5 shutdown: %s", exc)
        self._live = False

    def invalidate(self) -> None:
        self._live = False

    def health(self, *, lock_timeout_s: float = 3.0) -> tuple[bool, str]:
        try:
            with mt5_ipc_lock(timeout_s=lock_timeout_s):
                self.ensure(force_reinit=False)
                import MetaTrader5 as mt5  # type: ignore[import]

                info = mt5.terminal_info()
                if info is None:
                    return False, f"MT5: {mt5.last_error()}"
                if not getattr(info, "connected", False):
                    return False, "MT5 终端未联网或未登录"
                return True, str(getattr(info, "name", "MT5"))
        except Mt5IpcLockTimeout:
            return False, "MT5 通道忙（inbox/trail 占用中）"
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)

    def run(self, fn: Callable[[], T], *, lock_timeout_s: float = 20.0, retries: int = 1) -> T:
        """Run *fn* with IPC lock and live session; retry once on IPC loss."""
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                with mt5_ipc_lock(timeout_s=lock_timeout_s):
                    self.ensure(force_reinit=attempt > 0)
                    return fn()
            except Mt5IpcLockTimeout:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                code = _last_error_code()
                if code in _IPC_ERROR_CODES and attempt < retries:
                    logger.warning("MT5 IPC error %s, re-init (attempt %s)", code, attempt + 1)
                    self.invalidate()
                    continue
                raise
        assert last_exc is not None
        raise last_exc
