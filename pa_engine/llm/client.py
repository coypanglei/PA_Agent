"""Shared OpenAI-compatible client and sqlite cache for LLM enums."""
from __future__ import annotations

import json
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


def _json_complete(text: str) -> bool:
    """True when ``text`` contains a balanced top-level JSON object."""
    start = text.find("{")
    if start < 0:
        return False
    depth = 0
    in_str = esc = False
    for ch in text[start:]:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return True
    return False


def _slice_json(text: str) -> str:
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start >= 0 and end > start else text


def _truthy_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "enabled", "enable")


def _llm_thinking_params() -> tuple[dict, str | None]:
    """``PA_ENGINE_LLM_THINKING`` (default off) and ``PA_ENGINE_LLM_REASONING_EFFORT`` (low/medium/high)."""
    if not _truthy_env("PA_ENGINE_LLM_THINKING", default=False):
        return {"thinking": {"type": "disabled"}, "enable_thinking": False}, None
    effort = (os.environ.get("PA_ENGINE_LLM_REASONING_EFFORT") or "high").strip().lower()
    if effort not in ("low", "medium", "high"):
        effort = "high"
    return {"thinking": {"type": "enabled"}, "enable_thinking": True}, effort


def openai_completion_from_env() -> tuple[Completion, str]:
    """PA_ENGINE_LLM_BASE_URL / PA_ENGINE_LLM_API_KEY / PA_ENGINE_LLM_MODEL.

    Streaming on by default (``PA_ENGINE_LLM_STREAM=0`` for one-shot). No ``max_tokens``
    unless ``PA_ENGINE_LLM_MAX_TOKENS`` is set. Thinking via ``PA_ENGINE_LLM_THINKING`` and
    ``PA_ENGINE_LLM_REASONING_EFFORT`` (Jet Hub: thinking.type enabled/disabled + reasoning_effort).
    Streams ``reasoning_content`` then JSON in ``content``; we stop when content has a full object.
    """
    from openai import OpenAI

    model = os.environ.get("PA_ENGINE_LLM_MODEL", "buddy/deepseek-v4.1-flash")
    client = OpenAI(base_url=os.environ.get("PA_ENGINE_LLM_BASE_URL"), api_key=os.environ.get("PA_ENGINE_LLM_API_KEY"),
                    timeout=float(os.environ.get("PA_ENGINE_LLM_TIMEOUT", "180")))
    use_stream = os.environ.get("PA_ENGINE_LLM_STREAM", "1") != "0"
    max_tokens_env = os.environ.get("PA_ENGINE_LLM_MAX_TOKENS")  # unset = no cap
    extra_body, reasoning_effort = _llm_thinking_params()

    def _one_shot(messages: list) -> str:
        kw: dict = {
            "model": model,
            "temperature": 0,
            "messages": messages,
            "extra_body": extra_body,
        }
        if reasoning_effort:
            kw["reasoning_effort"] = reasoning_effort
        if max_tokens_env:
            kw["max_tokens"] = int(max_tokens_env)
        if use_stream:
            content_parts: list[str] = []
            reason_parts: list[str] = []
            stream = client.chat.completions.create(stream=True, **kw)
            for ev in stream:
                if not ev.choices:
                    continue
                delta = ev.choices[0].delta
                piece = getattr(delta, "content", None) or ""
                if piece:
                    content_parts.append(piece)
                    joined = "".join(content_parts)
                    if _json_complete(joined):
                        return _slice_json(joined)
                rpiece = getattr(delta, "reasoning_content", None) or ""
                if rpiece:
                    reason_parts.append(rpiece)
            text = "".join(content_parts).strip()
            if text and "{" in text:
                return _slice_json(text)
            alt = "".join(reason_parts).strip()
            return _slice_json(alt) if "{" in alt else text
        r = client.chat.completions.create(**kw)
        msg = r.choices[0].message
        text = (msg.content or "").strip()
        if text and "{" in text:
            return _slice_json(text)
        alt = (getattr(msg, "reasoning_content", None) or "").strip()
        return _slice_json(alt) if "{" in alt else text

    def complete(system: str, user: str) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return _one_shot(messages)

    return complete, model


def load_prompt(name: str) -> str:
    return (PROMPT_DIR / name).read_text(encoding="utf-8")


def extract_json(raw: str) -> dict:
    text = raw.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no json object")
    return json.loads(text[start : end + 1])
