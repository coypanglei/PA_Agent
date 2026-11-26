"""Unit tests for MT5 execution audit helpers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pa_agent.mt5_bridge.execution_audit import (
    decision_snapshot,
    evaluate_compliance,
    reason_code_from_message,
    register_inbox_written,
)
from pa_agent.mt5_bridge.execution_report import build_report_markdown, load_jsonl_events


def test_reason_code_gate_k1():
    msg = "gate: K1 high 4192.89 at/above stop 4181.15"
    assert reason_code_from_message(msg) == "gate_k1_stop_invalidated"


def test_decision_snapshot_rr():
    dec = {
        "order_type": "限价单",
        "order_direction": "做空",
        "entry_price": 4180.0,
        "stop_loss_price": 4185.0,
        "take_profit_price": 4170.0,
    }
    snap = decision_snapshot(dec)
    assert snap["rr_at_decision"] == pytest.approx(2.0)


def test_compliance_gate_reject_ok():
    doc = {
        "decision_intent": {"entry_price": 4180, "order_type": "限价单"},
        "latest": {
            "gate": {"allowed": False, "reason_code": "gate_k1_stop_invalidated"},
            "execute": {"ok": False, "reason_code": "gate_k1_stop_invalidated"},
        },
    }
    comp = evaluate_compliance(doc, min_rr=1.2)
    assert comp["strict"] is True
    assert comp["violations"] == []


def test_register_inbox_written_creates_sidecar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "pa_agent.mt5_bridge.execution_audit.MT5_AUDIT_DIR",
        tmp_path / "audit",
    )
    log = tmp_path / "mt5_execution.jsonl"
    monkeypatch.setattr(
        "pa_agent.mt5_bridge.execution_audit.MT5_EXECUTION_LOG_PATH",
        log,
    )
    register_inbox_written(
        "test_record_1",
        symbol="XAUUSD",
        timeframe="15m",
        decision={
            "order_type": "限价单",
            "order_direction": "做多",
            "entry_price": 100.0,
            "stop_loss_price": 99.0,
            "take_profit_price": 102.0,
        },
        inbox_path="records/mt5_inbox/test.json",
    )
    sidecar = tmp_path / "audit" / "test_record_1.json"
    assert sidecar.is_file()
    doc = json.loads(sidecar.read_text(encoding="utf-8"))
    assert doc["record_id"] == "test_record_1"
    assert log.read_text(encoding="utf-8").strip()


def test_build_report_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "pa_agent.mt5_bridge.execution_report.MT5_EXECUTION_LOG_PATH",
        tmp_path / "empty.jsonl",
    )
    monkeypatch.setattr(
        "pa_agent.mt5_bridge.execution_report.MT5_AUDIT_DIR",
        tmp_path / "audit",
    )
    md = build_report_markdown(days=1)
    assert "执行审计报告" in md
    assert load_jsonl_events(tmp_path / "missing.jsonl") == []
