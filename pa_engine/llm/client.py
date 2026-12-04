"""Shared OpenAI-compatible client and sqlite cache for LLM enums."""
from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Callable

from pa_engine.config import ROOT

logger = logging.getLogger(__name__)

CACHE_PATH = ROOT / "data" / "llm_cache.sqlite"
PROMPT_DIR = Path(__file__).with_name("prompts")
Completion = Callable[[str, str], str]


class LlmCache:
    def __init__(self, path: Path = CACHE_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute(
            "create table if not exists veto (signal_id text, prompt text, model text, verdict text, reason text,"
            " raw text, ts integer, primary key (signal_id, prompt, model))"
        )
        self.db.execute(
            "create table if not exists context (key text, prompt text, model text, day_type text, bias text,"
            " raw text, ts integer, primary key (key, prompt, model))"
        )
        self.db.execute(
            "create table if not exists tp1 (trade_key text, prompt text, model text, action text, reason text,"
            " raw text, ts integer, primary key (trade_key, prompt, model))"
        )
        self.db.commit()

    # Back-compat with the original VetoCache API
    def get(self, sid: str, prompt: str, model: str) -> tuple[str, str] | None:
        return self.get_veto(sid, prompt, model)

    def put(self, sid: str, prompt: str, model: str, verdict: str, reason: str, raw: str) -> None:
        self.put_veto(sid, prompt, model, verdict, reason, raw)

    def get_veto(self, sid: str, prompt: str, model: str) -> tuple[str, str] | None:
        row = self.db.execute("select verdict, reason from veto where signal_id=? and prompt=? and model=?",
                              (sid, prompt, model)).fetchone()
        return (row[0], row[1]) if row else None

    def put_veto(self, sid: str, prompt: str, model: str, verdict: str, reason: str, raw: str) -> None:
        self.db.execute("insert or replace into veto values (?,?,?,?,?,?,?)",
                        (sid, prompt, model, verdict, reason, raw, int(time.time())))
        self.db.commit()

    def get_context(self, key: str, prompt: str, model: str) -> tuple[str, str] | None:
        row = self.db.execute("select day_type, bias from context where key=? and prompt=? and model=?",
                              (key, prompt, model)).fetchone()
        return (row[0], row[1]) if row else None

    def put_context(self, key: str, prompt: str, model: str, day_type: str, bias: str, raw: str) -> None:
        self.db.execute("insert or replace into context values (?,?,?,?,?,?,?)",
                        (key, prompt, model, day_type, bias, raw, int(time.time())))
        self.db.commit()

    def get_tp1(self, key: str, prompt: str, model: str) -> tuple[str, str] | None:
        row = self.db.execute("select action, reason from tp1 where trade_key=? and prompt=? and model=?",
                              (key, prompt, model)).fetchone()
        return (row[0], row[1]) if row else None

    def put_tp1(self, key: str, prompt: str, model: str, action: str, reason: str, raw: str) -> None:
        self.db.execute("insert or replace into tp1 values (?,?,?,?,?,?,?)",
                        (key, prompt, model, action, reason, raw, int(time.time())))
        self.db.commit()

    def counts(self) -> dict[str, int]:
        return {t: int(self.db.execute(f"select count(*) from {t}").fetchone()[0]) for t in ("veto", "context", "tp1")}


def openai_completion_from_env() -> tuple[Completion, str]:
    """PA_ENGINE_LLM_BASE_URL / PA_ENGINE_LLM_API_KEY / PA_ENGINE_LLM_MODEL."""
    from openai import OpenAI

    model = os.environ.get("PA_ENGINE_LLM_MODEL", "buddy/deepseek-v4.1-flash")
    client = OpenAI(base_url=os.environ.get("PA_ENGINE_LLM_BASE_URL"), api_key=os.environ.get("PA_ENGINE_LLM_API_KEY"),
                    timeout=float(os.environ.get("PA_ENGINE_LLM_TIMEOUT", "90")))

    def complete(system: str, user: str) -> str:
        # DeepSeek V4.1 via Jet Hub still writes a short internal trace; with thinking disabled
        # content appears only if max_tokens is large enough (~1024). Fall back to reasoning_content.
        kwargs: dict = {
            "model": model,
            "temperature": 0,
            "max_tokens": int(os.environ.get("PA_ENGINE_LLM_MAX_TOKENS", "1024")),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "extra_body": {"thinking": {"type": "disabled"}, "enable_thinking": False},
        }
        r = client.chat.completions.create(**kwargs)
        msg = r.choices[0].message
        text = (msg.content or "").strip()
        if not text:
            text = (getattr(msg, "reasoning_content", None) or "").strip()
        return text

    return complete, model


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")


def extract_json(raw: str) -> dict:
    text = raw.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no json object")
    import json
    return json.loads(text[start : end + 1])
