"""Load trade signals from trade_records CSV exports."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class TradeSignal:
    record_time: datetime
    symbol: str
    timeframe: str
    order_type: str
    order_direction: str
    entry_price: float | None
    stop_loss_price: float | None
    take_profit_price: float | None
    model: str = ""
    reasoning_snippet: str = ""


def _parse_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_time(value: str) -> datetime:
    text = (value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"unsupported record_time: {value!r}")


def load_trade_signals_from_csv(path: Path) -> list[TradeSignal]:
    path = Path(path)
    rows: list[TradeSignal] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ot = (row.get("order_type") or "").strip()
            if ot in ("不下单", "no_order"):
                continue
            entry = _parse_float(row.get("entry_price"))
            sl = _parse_float(row.get("stop_loss_price"))
            tp = _parse_float(row.get("take_profit_price"))
            if entry is None or sl is None or tp is None:
                continue
            reasoning = (row.get("reasoning") or "")[:120]
            rows.append(
                TradeSignal(
                    record_time=_parse_time(
                        (row.get("record_time") or row.get("signal_time") or "").strip()
                    ),
                    symbol=(row.get("symbol") or "").strip(),
                    timeframe=(row.get("timeframe") or "").strip(),
                    order_type=ot,
                    order_direction=(row.get("order_direction") or "").strip(),
                    entry_price=entry,
                    stop_loss_price=sl,
                    take_profit_price=tp,
                    model=(row.get("model") or "").strip(),
                    reasoning_snippet=reasoning,
                )
            )
    rows.sort(key=lambda s: s.record_time)
    return rows
