"""Aggregate backtest outcomes by PA labels from trade_records CSV."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


CLOSED = frozenset({"stop", "target"})


def _parse_dt(text: str) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _minute_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def load_csv_pa_rows(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append({k: (v or "").strip() for k, v in row.items()})
    return rows


def index_csv_by_decision_minute(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        dt = _parse_dt(row.get("record_time") or row.get("signal_time") or "")
        if dt is None:
            continue
        key = _minute_key(dt)
        if key not in out:
            out[key] = row
    return out


PA_FIELDS = (
    "diag_cycle_position",
    "diag_direction",
    "s2_always_in",
    "s2_bar_type",
    "s2_signal_bar_pattern",
    "s2_signal_bar_quality",
    "s2_second_entry_type",
    "order_type",
    "decision_stance",
)


@dataclass
class Bucket:
    n: int = 0
    wins: int = 0
    losses: int = 0
    sum_r: float = 0.0
    cancelled: int = 0
    unfilled: int = 0

    def add(self, trade: dict[str, Any]) -> None:
        self.n += 1
        oc = str(trade.get("outcome") or "")
        if oc in CLOSED:
            r = float(trade.get("pnl_r") or 0.0)
            self.sum_r += r
            if oc == "target":
                self.wins += 1
            else:
                self.losses += 1
        elif oc in ("cancelled", "replaced", "expired"):
            self.cancelled += 1
        else:
            self.unfilled += 1

    @property
    def closed(self) -> int:
        return self.wins + self.losses

    @property
    def win_rate(self) -> float | None:
        if self.closed <= 0:
            return None
        return self.wins / self.closed

    @property
    def avg_r(self) -> float | None:
        if self.closed <= 0:
            return None
        return self.sum_r / self.closed


def _field_value(pa_row: dict[str, str] | None, name: str) -> str:
    if not pa_row:
        return "(无标注)"
    val = (pa_row.get(name) or "").strip()
    return val or "(空)"


def summarize_by_dimension(
    trades: list[dict[str, Any]],
    csv_by_minute: dict[str, dict[str, str]],
    *,
    dimension: str,
    min_closed: int = 1,
) -> list[dict[str, Any]]:
    buckets: dict[str, Bucket] = defaultdict(Bucket)
    for t in trades:
        decision = str(t.get("decision") or "")
        pa = csv_by_minute.get(decision)
        label = _field_value(pa, dimension)
        buckets[label].add(t)

    rows: list[dict[str, Any]] = []
    for label, b in buckets.items():
        if b.closed < min_closed and dimension != "_all":
            continue
        rows.append(
            {
                "label": label,
                "attempts": b.n,
                "closed": b.closed,
                "wins": b.wins,
                "losses": b.losses,
                "win_rate": None if b.win_rate is None else round(b.win_rate, 3),
                "sum_r": round(b.sum_r, 3),
                "avg_r": None if b.avg_r is None else round(b.avg_r, 3),
                "cancelled_or_unfilled": b.cancelled + b.unfilled,
            }
        )
    rows.sort(key=lambda r: (-(r["closed"] or 0), r.get("avg_r") or -999))
    return rows


def summarize_pa_combos(
    trades: list[dict[str, Any]],
    csv_by_minute: dict[str, dict[str, str]],
    *,
    min_closed: int = 2,
) -> list[dict[str, Any]]:
    buckets: dict[str, Bucket] = defaultdict(Bucket)
    for t in trades:
        decision = str(t.get("decision") or "")
        pa = csv_by_minute.get(decision)
        cycle = _field_value(pa, "diag_cycle_position")
        pattern = _field_value(pa, "s2_signal_bar_pattern")
        bar_type = _field_value(pa, "s2_bar_type")
        ot = _field_value(pa, "order_type") if pa else str(t.get("order_type") or "")
        label = f"{cycle} · {pattern} · K型{bar_type} · {ot}"
        buckets[label].add(t)

    rows: list[dict[str, Any]] = []
    for label, b in buckets.items():
        if b.closed < min_closed:
            continue
        rows.append(
            {
                "combo": label,
                "closed": b.closed,
                "wins": b.wins,
                "losses": b.losses,
                "win_rate": round(b.win_rate or 0.0, 3),
                "sum_r": round(b.sum_r, 3),
                "avg_r": round(b.avg_r or 0.0, 3),
            }
        )
    rows.sort(key=lambda r: (r["win_rate"], -r["closed"]))
    return rows


def build_pattern_report(
    trades: list[dict[str, Any]],
    csv_path: Path,
) -> dict[str, Any]:
    csv_rows = load_csv_pa_rows(csv_path)
    by_min = index_csv_by_decision_minute(csv_rows)
    matched = sum(1 for t in trades if (t.get("decision") or "") in by_min)
    report = {
        "csv": str(csv_path),
        "trade_rows": len(trades),
        "csv_rows": len(csv_rows),
        "matched_decisions": matched,
        "by_cycle_position": summarize_by_dimension(trades, by_min, dimension="diag_cycle_position"),
        "by_signal_pattern": summarize_by_dimension(trades, by_min, dimension="s2_signal_bar_pattern"),
        "by_bar_type": summarize_by_dimension(trades, by_min, dimension="s2_bar_type"),
        "by_order_type": summarize_by_dimension(trades, by_min, dimension="order_type"),
        "by_always_in": summarize_by_dimension(trades, by_min, dimension="s2_always_in"),
        "combo_lowest_win_rate": summarize_pa_combos(trades, by_min, min_closed=2),
    }
    return report