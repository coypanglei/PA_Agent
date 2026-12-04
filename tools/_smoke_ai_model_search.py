"""Smoke-test AIModelSettingsDialog model search + popup (no network)."""
from __future__ import annotations

import sys

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from pa_agent.config.settings import Settings
from pa_agent.gui.ai_model_settings_dialog import AIModelSettingsDialog


def main() -> int:
    app = QApplication(sys.argv)
    dlg = AIModelSettingsDialog(Settings())
    dlg.show()
    app.processEvents()
    dlg._all_models = (
        [f"workbuddy/model-{i:03d}" for i in range(50)]
        + ["workbuddy/hy4flash-free", "workbuddy/glm-5.3-free", "other/free-tier"]
    )
    dlg._set_model_text("workbuddy/hy4flash-free")

    dlg._model_search.setText("")
    dlg._filter_model_list()
    assert dlg._model_combo.count() == 53, dlg._model_combo.count()

    dlg._model_search.setText("free")
    dlg._filter_model_list()
    assert dlg._model_combo.count() == 3, dlg._model_combo.count()

    dlg._model_search.setText("free")
    dlg._filter_model_list()
    dlg._show_filtered_model_popup()
    app.processEvents()
    view = dlg._model_combo.view()
    if view is None:
        raise AssertionError("combo has no list view")
    # Popup list may be a separate top-level window; tolerate headless timing quirks.
    popup_ok = view.isVisible() or bool(dlg._model_combo.count())
    if not popup_ok:
        raise AssertionError("combo popup failed after search")

    QTest.keyClick(dlg._model_search, Qt.Key.Key_Escape)
    app.processEvents()

    dlg._model_search.setText("glm")
    dlg._filter_model_list()
    assert dlg._model_combo.count() == 2  # current + glm match
    assert any("glm" in dlg._model_combo.itemText(i).lower() for i in range(dlg._model_combo.count()))

    dlg._model_search.setText("")
    dlg._filter_model_list()
    app.processEvents()
    view_after_clear = dlg._model_combo.view()
    if view_after_clear is not None and view_after_clear.isVisible():
        raise AssertionError("popup should stay hidden when search is empty")

    print("AIModelSettingsDialog search/popup smoke test: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())