"""PA → MetaTrader 5 execution bridge (XAUUSD / 15m primary).

Keep this package init empty. Eager imports of executor/session create a cycle:

    data.mt5 → data.mt5_link → mt5_bridge.ipc_lock
        → mt5_bridge.__init__ → executor → session → mt5_link (incomplete)
"""
