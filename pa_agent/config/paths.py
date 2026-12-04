"""Centralised path constants for PA Agent.

All runtime directories are rooted at PROJECT_ROOT.
Import this module everywhere instead of hard-coding paths.
"""
from __future__ import annotations
from pathlib import Path

# ── Root ──────────────────────────────────────────────────────────────────────
# Resolve dynamically: this file is pa_agent/config/paths.py, so go up 3 levels.
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent.parent

# ── Prompt engineering assets (read-only at runtime) ─────────────────────────
PROMPT_DIR: Path = PROJECT_ROOT / "prompt_engineering"

# Alias kept for backward compat with design doc
PA_AGENT_DIR: Path = PROJECT_ROOT

# ── Runtime write directories ─────────────────────────────────────────────────
RECORDS_PENDING_DIR: Path = PROJECT_ROOT / "records" / "pending"
EXPERIENCE_DIR: Path = PROJECT_ROOT / "experience"
CONFIG_DIR: Path = PROJECT_ROOT / "config"
LOGS_DIR: Path = PROJECT_ROOT / "logs"
MT5_EXECUTION_LOG_PATH: Path = LOGS_DIR / "mt5_execution.jsonl"
TOKEN_USAGE_LOG_PATH: Path = LOGS_DIR / "token_usage.jsonl"
MARKET_DATA_DB_PATH: Path = LOGS_DIR / "market_data.sqlite"
REPLAY_TOKEN_LOG_PATH: Path = LOGS_DIR / "replay_token.jsonl"
MT5_SIGNALS_INBOX_DIR: Path = PROJECT_ROOT / "records" / "mt5_inbox"
MT5_OPEN_PLANS_DIR: Path = PROJECT_ROOT / "records" / "mt5_open_plans"
MT5_AUDIT_DIR: Path = PROJECT_ROOT / "records" / "mt5_audit"
MT5_EXECUTION_REPORT_DIR: Path = LOGS_DIR / "reports"

# ── Individual file paths ─────────────────────────────────────────────────────
FEISHU_JSON_LEGACY_PATH: Path = CONFIG_DIR / "feishu.json"
SETTINGS_JSON_PATH: Path = CONFIG_DIR / "settings.json"
LOG_FILE_PATH: Path = LOGS_DIR / "pa_agent.log"
CRASH_LOG_PATH: Path = LOGS_DIR / "crash.log"
