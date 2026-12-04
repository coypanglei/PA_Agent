"""Deterministic ids: same inputs -> same id across runs and processes."""
from __future__ import annotations

import hashlib


def stable_id(*parts: object, length: int = 12) -> str:
    raw = "|".join("" if p is None else (f"{p:.5f}" if isinstance(p, float) else str(p)) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:length]
