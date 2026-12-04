"""Which PA lanes send orders to MT5 (analysis/persistence is unchanged)."""
from __future__ import annotations

from typing import Any

_MT5_LANE_IDS = frozenset({"production", "no_htf", "no_cap"})


def resolve_mt5_live_lanes(settings: Any) -> frozenset[str]:
    """Active MT5 execution lanes.

    When ``general.mt5_live_lanes`` is set (including ``[]``), it is authoritative.
    When ``None``, fall back to legacy ``main_lane_mt5_execute`` + ``shadow_mt5_execute``.
    """
    general = getattr(settings, "general", None)
    explicit = getattr(general, "mt5_live_lanes", None)
    if explicit is not None:
        if not isinstance(explicit, list):
            return frozenset()
        out: list[str] = []
        for item in explicit:
            sid = str(item).strip()
            if sid in _MT5_LANE_IDS and sid not in out:
                out.append(sid)
        return frozenset(out)

    legacy: set[str] = set()
    if getattr(general, "main_lane_mt5_execute", True):
        legacy.add("production")
    if getattr(general, "shadow_mt5_execute", True):
        from pa_agent.mt5_bridge.magic_registry import shadow_lane_ids

        legacy.update(shadow_lane_ids(settings))
    return frozenset(legacy)


def mt5_lane_enabled(settings: Any, lane_id: str) -> bool:
    return str(lane_id) in resolve_mt5_live_lanes(settings)