"""Regression tests for the parent conftest's actual isolation implementation."""
from __future__ import annotations

import builtins
import importlib.util
import io
import os
from pathlib import Path
import sys
from types import ModuleType

import pytest

from pa_agent.config import paths
from pa_agent.config.settings import Settings, load_settings, save_settings


def _parent_conftest():
    # Load the real parent implementation without requiring pytester/plugins.
    spec = importlib.util.spec_from_file_location(
        "_settings_isolation_parent", Path(__file__).parents[1] / "conftest.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name)
    return module


def test_parent_autouse_redirects_default_save(_protect_real_settings_json, tmp_path):
    assert paths.SETTINGS_JSON_PATH == _protect_real_settings_json
    assert paths.SETTINGS_JSON_PATH.is_relative_to(tmp_path)
    settings = load_settings()
    settings.general.analysis_bar_count = 321
    save_settings(settings)
    assert load_settings().general.analysis_bar_count == 321


def test_test_monkeypatch_can_override_and_undo(monkeypatch, tmp_path, _protect_real_settings_json):
    custom = tmp_path / "custom.json"
    monkeypatch.setattr(paths, "SETTINGS_JSON_PATH", custom)
    save_settings(Settings())
    assert custom.is_file()
    monkeypatch.undo()
    assert paths.SETTINGS_JSON_PATH == _protect_real_settings_json
    save_settings(Settings())


def test_helper_redirects_only_matching_paths_and_cleans_late_imports(tmp_path, monkeypatch):
    parent = _parent_conftest()
    live = tmp_path / "pretend-live" / "settings.json"
    live.parent.mkdir()
    live.write_text('{"sentinel": true}', encoding="utf-8")
    consumer = ModuleType("_settings_consumer")
    consumer.alias = live
    consumer.other = tmp_path / "unrelated.json"
    late = ModuleType("_settings_late_consumer")
    monkeypatch.setitem(sys.modules, consumer.__name__, consumer)
    monkeypatch.setitem(sys.modules, late.__name__, late)
    original_other = consumer.other
    isolated = tmp_path / "isolated" / "settings.json"
    with parent._isolated_settings(live, isolated):
        assert consumer.alias == isolated
        assert consumer.other == original_other
        late.SETTINGS_JSON_PATH = consumer.alias
        save_settings(Settings(), consumer.alias)
        assert live.read_text(encoding="utf-8") == '{"sentinel": true}'
        # Model defaults are independent of the simulated live configuration.
        assert load_settings(isolated).general.last_symbol == Settings().general.last_symbol
    assert consumer.alias == live
    assert late.SETTINGS_JSON_PATH == live
    assert live.read_text(encoding="utf-8") == '{"sentinel": true}'


def test_helper_never_reads_live_or_rolls_back_external_changes(tmp_path, monkeypatch):
    parent = _parent_conftest()
    live = tmp_path / "pretend-live.json"
    live.write_text("before", encoding="utf-8")
    real_open = builtins.open
    real_io_open = io.open

    def forbid_live_read(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and Path(file) == live:
            raise AssertionError("Isolation must not read the live configuration")
        return real_open(file, *args, **kwargs)

    def forbid_live_io_read(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and Path(file) == live:
            raise AssertionError("Isolation must not read the live configuration")
        return real_io_open(file, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", forbid_live_read)
        patch.setattr(io, "open", forbid_live_io_read)
        with parent._isolated_settings(live, tmp_path / "isolated.json"):
            # Simulate a separate process updating the file via an unpatched
            # handle. Teardown must leave that update intact.
            with real_open(live, "w", encoding="utf-8") as handle:
                handle.write("external update")
    assert live.read_text(encoding="utf-8") == "external update"


@pytest.mark.parametrize("operation", ["path", "builtin", "io", "os", "unlink", "replace"])
def test_explicit_live_writes_blocked_before_mutation(tmp_path, operation):
    parent = _parent_conftest()
    live = tmp_path / "pretend-live.json"
    live.write_text("sentinel", encoding="utf-8")
    replacement = tmp_path / "replacement.json"
    replacement.write_text("replacement", encoding="utf-8")
    with parent._isolated_settings(live, tmp_path / "isolated.json"):
        with pytest.raises(PermissionError, match="live settings"):
            if operation == "path":
                live.write_text("changed", encoding="utf-8")
            elif operation == "builtin":
                builtins.open(live, "w")
            elif operation == "io":
                io.open(live, "w")
            elif operation == "os":
                os.open(live, os.O_WRONLY | os.O_TRUNC)
            elif operation == "unlink":
                live.unlink()
            else:
                replacement.replace(live)
        assert live.read_text(encoding="utf-8") == "sentinel"
    assert live.read_text(encoding="utf-8") == "sentinel"


def test_missing_live_file_is_never_created_and_exception_does_not_restore(tmp_path):
    parent = _parent_conftest()
    live = tmp_path / "missing-live.json"
    with pytest.raises(RuntimeError, match="test failure"):
        with parent._isolated_settings(live, tmp_path / "isolated.json") as isolated:
            save_settings(Settings(), isolated)
            with pytest.raises(PermissionError):
                live.write_text("forbidden", encoding="utf-8")
            raise RuntimeError("test failure")
    assert not live.exists()
