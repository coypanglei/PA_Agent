"""Isolate settings before each test without reading or restoring live credentials.

Only references to the exact live settings file are redirected. Other runtime
paths are deliberately unchanged. This function-scoped protection does not cover
collection-time or session/module-scoped fixture side effects.
"""
from __future__ import annotations

import builtins
from contextlib import contextmanager
import io
import os
from pathlib import Path
import sys
from types import ModuleType

import pytest

from pa_agent.config.paths import SETTINGS_JSON_PATH as _REAL_SETTINGS_PATH


def _same_path(value, expected):
    if not isinstance(value, (str, bytes, os.PathLike)):
        return False
    return Path(os.fsdecode(value)).resolve() == expected.resolve()


def _redirect_settings_references(patch, original, replacement):
    # Inspect dictionaries, avoiding module __getattr__ and importing GUI/MT5.
    for module in tuple(sys.modules.values()):
        if not isinstance(module, ModuleType) or vars(module).get("__name__") == __name__:
            continue
        for name, value in tuple(vars(module).items()):
            if isinstance(value, Path) and _same_path(value, original):
                if patch is None:
                    setattr(module, name, replacement)
                else:
                    patch.setattr(module, name, replacement)


def _deny_live_settings_writes(patch, live_path):
    def check(path):
        if _same_path(path, live_path):
            raise PermissionError("Tests must not write the live settings file")

    for module, name in ((builtins, "open"), (io, "open")):
        original = getattr(module, name)

        def guarded_open(file, mode="r", *args, _open=original, **kwargs):
            if any(flag in mode for flag in "wax+"):
                check(file)
            return _open(file, mode, *args, **kwargs)

        patch.setattr(module, name, guarded_open)

    original_os_open = os.open

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            check(path)
        return original_os_open(path, flags, *args, **kwargs)

    patch.setattr(os, "open", guarded_os_open)
    for name in ("unlink", "remove", "rename", "replace"):
        original = getattr(os, name)

        def guarded_mutation(src, *args, _operation=original, _name=name, **kwargs):
            check(src)
            if _name in ("rename", "replace"):
                check(args[0] if args else kwargs["dst"])
            return _operation(src, *args, **kwargs)

        patch.setattr(os, name, guarded_mutation)


@contextmanager
def _isolated_settings(live_path, isolated_path):
    from pa_agent.config.settings import Settings, save_settings

    # A fresh credential-free configuration, never a copy of live secrets.
    save_settings(Settings(), isolated_path)
    with pytest.MonkeyPatch.context() as patch:
        _deny_live_settings_writes(patch, live_path)
        _redirect_settings_references(patch, live_path, isolated_path)
        try:
            yield isolated_path
        finally:
            # Modules first imported during the test may retain the temporary
            # path. Reset those references too, so the next test gets its copy.
            _redirect_settings_references(None, isolated_path, live_path)


@pytest.fixture(autouse=True)
def _protect_real_settings_json(tmp_path):
    # Own patch context keeps test-requested monkeypatch.undo() safe and permits
    # tests to override individual settings paths in their usual way.
    with _isolated_settings(_REAL_SETTINGS_PATH, tmp_path / "config" / "settings.json") as path:
        yield path
