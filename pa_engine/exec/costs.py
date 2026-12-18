"""Simplified per-lot costs in account currency, with broker-midnight rollovers.

Exit indices identify bars, whose reported exit timestamps are bar closes. A close
at midnight is treated as occurring before that boundary. Intrabar execution time
is unavailable. No triple-swap, holidays, or broker-specific rollover is modeled.
Trade metadata exposes the included costs for money post-processing.
"""
from __future__ import annotations

DAY_MS = 86_400_000


def per_lot_costs(params, bars, pos):
    """Return round-turn commission and fraction-weighted overnight cost per lot."""
    server = bars.ts_server if bars.ts_server is not None else bars.ts + 2 * 3_600_000
    entry_day = int(server[pos.fill_idx]) // DAY_MS
    overnight_days = sum(leg.frac * max(0, (int(server[leg.exit_idx]) + bars.tf_ms - 1) // DAY_MS - entry_day)
                         for leg in pos.legs)
    rate = params.overnight_long_per_lot if pos.side == 1 else params.overnight_short_per_lot
    return float(params.commission_per_lot), float(rate * overnight_days), float(overnight_days)
