"""Persist open tp1_trail plans (leg A / leg B tickets)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pa_agent.config.paths import MT5_OPEN_PLANS_DIR

LEG_COMMENT_A = "PA-A"
LEG_COMMENT_B = "PA-B"
LEG_COMMENT_SINGLE = "PA-S"


@dataclass
class OpenTradePlan:
    plan_id: str
    symbol: str
    is_buy: bool
    entry: float
    stop: float
    tp1: float
    tp2: float | None
    magic: int
    ticket_a: int | None = None
    ticket_b: int | None = None
    plan_mode: str = "tp1_trail"
    tp1_partial_done: bool = False
    initial_volume: float = 0.0
    breakeven_applied: bool = False
    last_trail_bar_time: int = 0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> OpenTradePlan:
        return cls(
            plan_id=str(raw["plan_id"]),
            symbol=str(raw["symbol"]),
            is_buy=bool(raw["is_buy"]),
            entry=float(raw["entry"]),
            stop=float(raw["stop"]),
            tp1=float(raw["tp1"]),
            tp2=float(raw["tp2"]) if raw.get("tp2") is not None else None,
            magic=int(raw["magic"]),
            ticket_a=int(raw["ticket_a"]) if raw.get("ticket_a") else None,
            ticket_b=int(raw["ticket_b"]) if raw.get("ticket_b") else None,
            plan_mode=str(raw.get("plan_mode") or "tp1_trail"),
            tp1_partial_done=bool(raw.get("tp1_partial_done", False)),
            initial_volume=float(raw.get("initial_volume") or 0),
            breakeven_applied=bool(raw.get("breakeven_applied", False)),
            last_trail_bar_time=int(raw.get("last_trail_bar_time", 0)),
            created_at=str(raw.get("created_at") or ""),
        )


def _plan_path(plan_id: str) -> Path:
    MT5_OPEN_PLANS_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in plan_id)
    return MT5_OPEN_PLANS_DIR / f"{safe}.json"


def save_plan(plan: OpenTradePlan) -> Path:
    path = _plan_path(plan.plan_id)
    path.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_plan(plan_id: str) -> OpenTradePlan | None:
    path = _plan_path(plan_id)
    if not path.is_file():
        return None
    return OpenTradePlan.from_dict(json.loads(path.read_text(encoding="utf-8")))


def list_plans() -> list[OpenTradePlan]:
    MT5_OPEN_PLANS_DIR.mkdir(parents=True, exist_ok=True)
    out: list[OpenTradePlan] = []
    for p in sorted(MT5_OPEN_PLANS_DIR.glob("*.json")):
        try:
            out.append(OpenTradePlan.from_dict(json.loads(p.read_text(encoding="utf-8"))))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue
    return out


def delete_plan(plan_id: str) -> None:
    path = _plan_path(plan_id)
    if path.is_file():
        path.unlink()


def update_plan(plan: OpenTradePlan) -> None:
    save_plan(plan)
