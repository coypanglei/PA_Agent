from __future__ import annotations

from pa_agent.mt5_bridge.execution_store import audit_dsn


def test_audit_dsn_reads_env(monkeypatch):
    monkeypatch.setenv("PA_AUDIT_POSTGRES_DSN", "postgresql://u:p@localhost:5432/test")
    assert audit_dsn() == "postgresql://u:p@localhost:5432/test"