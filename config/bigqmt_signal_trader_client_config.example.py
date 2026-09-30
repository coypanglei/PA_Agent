# coding: utf-8
"""Copy to ``bigqmt_signal_trader_client_config.py`` (same folder or PA_Agent root).

Values must match the QMT-side ``bigqmt_signal_trader_local_config.py``.
Do not commit the real file.
"""
BIGQMT_ACCOUNT_ID = "YOUR_ACCOUNT_ID"
BIGQMT_RPC_TIMEOUT_SECONDS = 30.0

BIGQMT_REDIS_CONFIG = {
    "host": "127.0.0.1",
    "port": 6379,
    "db": 5,
    "username": "",
    "password": "",
    "transport": "redis",
}
