from __future__ import annotations

from datetime import datetime

from tools.engine_session_guard import Exposure, decide


def _at(hhmm: str) -> datetime:
    hour, minute = (int(part) for part in hhmm.split(":"))
    return datetime(2026, 12, 22, hour, minute)


def test_starts_before_entry_and_stops_after_flat_close():
    flat = Exposure(True, 0, 0)
    assert decide(_at("08:39"), entry_start="09:00", entry_end="16:00", weekend=False, exposure=flat) == "stop"
    assert decide(_at("08:40"), entry_start="09:00", entry_end="16:00", weekend=False, exposure=flat) == "start"
    assert decide(_at("15:59"), entry_start="09:00", entry_end="16:00", weekend=False, exposure=flat) == "start"
    assert decide(_at("16:00"), entry_start="09:00", entry_end="16:00", weekend=False, exposure=flat) == "stop"


def test_keeps_running_after_close_while_exposed_or_unknown():
    assert decide(_at("16:05"), entry_start="09:00", entry_end="16:00", weekend=False,
                  exposure=Exposure(True, 1, 0)) == "hold"
    assert decide(_at("16:05"), entry_start="09:00", entry_end="16:00", weekend=False,
                  exposure=Exposure(True, 0, 1)) == "hold"
    assert decide(_at("16:05"), entry_start="09:00", entry_end="16:00", weekend=False,
                  exposure=Exposure(False)) == "hold"


def test_weekend_stops_only_when_flat():
    assert decide(_at("12:00"), entry_start="09:00", entry_end="16:00", weekend=True,
                  exposure=Exposure(True, 0, 0)) == "stop"
    assert decide(_at("12:00"), entry_start="09:00", entry_end="16:00", weekend=True,
                  exposure=Exposure(True, 1, 0)) == "hold"
