"""Safety net: no test may leave the real ``config/settings.json`` modified.

The live trading loop re-reads that file every cycle. Several GUI/settings tests call code that
persists settings to the default path, which silently replaced live config with defaults
(``enabled=false``, ``dry_run=true``, no live lanes) while the bot was running.
"""
from __future__ import annotations

import pytest

from pa_agent.config.paths import SETTINGS_JSON_PATH


@pytest.fixture(autouse=True)
def _protect_real_settings_json():
    path = SETTINGS_JSON_PATH
    before = path.read_bytes() if path.is_file() else None
    try:
        yield
    finally:
        if before is None:
            if path.is_file():
                path.unlink()
        elif not path.is_file() or path.read_bytes() != before:
            path.write_bytes(before)
