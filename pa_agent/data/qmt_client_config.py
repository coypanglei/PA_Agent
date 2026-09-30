"""Apply Big QMT RPC client settings before importing ``xtquant``."""
from __future__ import annotations

import logging
import os
import sys
from typing import Any

from pa_agent.config.paths import CONFIG_DIR, PROJECT_ROOT
from pa_agent.data.base import DataSourceTransientError

logger = logging.getLogger(__name__)

_CONFIGURED = False


def _ensure_config_on_sys_path() -> None:
    for folder in (PROJECT_ROOT, CONFIG_DIR):
        key = str(folder.resolve())
        if key not in sys.path:
            sys.path.insert(0, key)


def _redis_config_from_qmt_settings(qmt: Any) -> dict[str, Any]:
    transport = (getattr(qmt, "transport", None) or "redis").strip() or "redis"
    cfg: dict[str, Any] = {
        "host": (getattr(qmt, "redis_host", None) or "127.0.0.1").strip(),
        "port": int(getattr(qmt, "redis_port", 6379) or 6379),
        "db": int(getattr(qmt, "redis_db", 5) or 5),
        "username": (getattr(qmt, "redis_username", None) or "").strip(),
        "password": (getattr(qmt, "redis_password", None) or "").strip(),
        "transport": transport,
    }
    if transport == "zmq":
        cfg["zmq"] = {
            "host": (getattr(qmt, "zmq_host", None) or cfg["host"] or "127.0.0.1").strip(),
        }
        zp = getattr(qmt, "zmq_port", None)
        if zp:
            cfg["zmq"]["port"] = int(zp)
    return cfg


def resolve_bigqmt_client_params(settings: Any | None = None) -> dict[str, Any]:
    """Merge file config, settings.json ``qmt`` section, and env vars."""
    _ensure_config_on_sys_path()
    from bigqmt_signal_trader.xtquant_compat import load_client_config

    loaded = load_client_config() or {}
    account_id = str(loaded.get("account_id") or "").strip()
    redis_config = dict(loaded.get("redis_config") or {})
    timeout = loaded.get("timeout_seconds")

    if settings is not None and getattr(settings, "qmt", None) is not None:
        qmt = settings.qmt
        sid = (getattr(qmt, "account_id", None) or "").strip()
        if sid:
            account_id = sid
            redis_config = _redis_config_from_qmt_settings(qmt)
            timeout = float(getattr(qmt, "rpc_timeout_seconds", None) or timeout or 30.0)

    account_id = account_id or str(os.environ.get("BIGQMT_ACCOUNT_ID") or "").strip()
    if timeout is None:
        timeout = float(os.environ.get("BIGQMT_RPC_TIMEOUT_SECONDS") or 30.0)
    return {
        "account_id": account_id,
        "redis_config": redis_config,
        "timeout_seconds": timeout,
        "config_module": loaded.get("module"),
    }


def apply_bigqmt_client_config(settings: Any | None = None, *, force: bool = False) -> None:
    """Call ``xtquant_compat.configure()`` so PA uses the same RPC as your QMT strategy."""
    global _CONFIGURED
    if _CONFIGURED and not force:
        return

    from pa_agent.data.qmt_bootstrap import ensure_xtquant_big_convert_on_path

    ensure_xtquant_big_convert_on_path()
    params = resolve_bigqmt_client_params(settings)
    account_id = params["account_id"]
    if not account_id:
        raise DataSourceTransientError(
            "未配置 Big QMT 账户 ID。任选其一：\n"
            "1) 在「通用设置 → QMT RPC」填写资金账号；\n"
            "2) 将 bigqmt_signal_trader_client_config.py 放到 PA_Agent 或 config 目录；\n"
            "3) 设置环境变量 BIGQMT_ACCOUNT_ID。\n"
            "（须与 QMT 策略里 bigqmt_signal_trader 使用的账号、Redis 一致）"
        )

    os.environ["BIGQMT_ACCOUNT_ID"] = account_id
    from bigqmt_signal_trader import xtquant_compat

    xtquant_compat.configure(
        account_id=account_id,
        redis_config=params["redis_config"] or None,
        timeout_seconds=params["timeout_seconds"],
    )
    _CONFIGURED = True
    logger.info(
        "Big QMT client configured account_id=%s module=%s redis_host=%s",
        account_id,
        params.get("config_module") or "settings/env",
        (params["redis_config"] or {}).get("host"),
    )
