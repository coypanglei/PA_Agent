"""PA MT5 magic numbers: production + shadow lanes (serve / trail / exposure)."""
from __future__ import annotations

from typing import Any

from pa_agent.config.settings import Settings

_DEFAULT_OFFSETS: dict[str, int] = {
    "no_htf": 1,
    "no_cap": 2,
}

_LANE_LABELS: dict[str, str] = {
    "production": "正式",
    "no_htf": "不卡1h",
    "no_cap": "无盖帽",
}


def production_magic(mt5_settings: Any) -> int:
    return int(getattr(mt5_settings, "magic_number", 20260410) or 20260410)


def shadow_lane_ids(root: Settings | Any) -> list[str]:
    general = getattr(root, "general", None)
    if not getattr(general, "shadow_scenarios_enabled", False):
        return []
    raw = list(getattr(general, "shadow_scenario_lanes", None) or [])
    out: list[str] = []
    for item in raw:
        sid = str(item).strip()
        if sid in _DEFAULT_OFFSETS and sid not in out:
            out.append(sid)
    return out[:3]


def shadow_magic_offset(root: Settings | Any, lane_id: str) -> int:
    general = getattr(root, "general", None)
    key = f"shadow_magic_offset_{lane_id}"
    explicit = getattr(general, key, None)
    if explicit is not None:
        return int(explicit)
    return int(_DEFAULT_OFFSETS.get(str(lane_id), 0))


def shadow_magic_number(root: Settings | Any, lane_id: str) -> int:
    mt5 = getattr(root, "mt5_execution", None)
    return production_magic(mt5) + shadow_magic_offset(root, lane_id)


def lane_magic_entries(root: Settings | Any) -> list[tuple[str, int, str]]:
    """(lane_id, magic, label) — production first, then enabled shadow lanes."""
    mt5 = getattr(root, "mt5_execution", None)
    entries: list[tuple[str, int, str]] = [
        ("production", production_magic(mt5), _LANE_LABELS["production"]),
    ]
    general = getattr(root, "general", None)
    if getattr(general, "shadow_scenarios_enabled", False):
        for lid in shadow_lane_ids(root):
            entries.append((lid, shadow_magic_number(root, lid), _LANE_LABELS.get(lid, lid)))
    return entries


def all_pa_magic_numbers(root: Settings | Any) -> list[int]:
    seen: set[int] = set()
    out: list[int] = []
    for _lid, magic, _label in lane_magic_entries(root):
        if magic not in seen:
            seen.add(magic)
            out.append(magic)
    return out


def magic_to_lane_label(root: Settings | Any, magic: int) -> str:
    for _lid, m, label in lane_magic_entries(root):
        if int(m) == int(magic):
            return label
    return f"M{magic}"