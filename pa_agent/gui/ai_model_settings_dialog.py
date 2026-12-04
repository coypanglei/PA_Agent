"""AI 模型设置对话框 — 只包含 AI 提供商相关字段."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QCompleter,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pa_agent.config.settings import Settings, save_settings
from pa_agent.config.paths import SETTINGS_JSON_PATH
from pa_agent.ai.qclaw_connector import (
    detect_qclaw,
    is_openclaw_model,
    should_use_qclaw_provider,
)
from pa_agent.ai.workbuddy_connector import (
    detect_workbuddy,
    is_openclaw_wb_model,
    should_use_workbuddy_provider,
)
from pa_agent.ai.trae_connector import (
    detect_trae_cn,
    is_openclaw_twc_model,
    should_use_trae_cn_provider,
)
from pa_agent.ai.qoder_connector import (
    detect_qoder_cn,
    is_openclaw_qc_model,
    should_use_qoder_cn_provider,
)

def list_openai_models(base_url: str, api_key: str, *, timeout: float = 4.0) -> tuple[list[str], str | None]:
    """GET ``{base_url}/models`` and return model ids (OpenAI-compatible)."""
    url = (base_url or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        return [], "Base URL 不是有效网址"
    req = urllib.request.Request(
        f"{url}/models",
        headers={"Authorization": f"Bearer {api_key or 'local'}"},
    )
    # Windows system proxy must not intercept the local bridge.
    handlers: list[urllib.request.BaseHandler] = []
    low = url.lower()
    if "127.0.0.1" in low or "localhost" in low or "[::1]" in low:
        handlers.append(urllib.request.ProxyHandler({}))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return [], f"拉取模型失败 HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return [], f"拉取模型失败：{exc}"
    data = payload.get("data") if isinstance(payload, dict) else None
    ids: list[str] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("id"):
                ids.append(str(item["id"]))
            elif isinstance(item, str) and item.strip():
                ids.append(item.strip())
    if not ids:
        return [], "接口没有返回可选模型"
    return ids, None


_API_KEY_HELP_URL = "https://my.feishu.cn/wiki/CUV1wUKWxiQGhekQdRvcZQQ2ncf"
_AGENT_TUTORIAL_URL = (
    "https://my.feishu.cn/wiki/BEdFwGJhaiATbukuD2HccSXCnrb?from=from_copylink"
)


class AIModelSettingsDialog(QDialog):
    """AI 模型 / 提供商配置对话框."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI 模型设置")
        self.setMinimumWidth(520)
        self._settings = settings
        self._all_models: list[str] = []
        self._setup_ui()
        self._load_values()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)

        provider_group = QGroupBox("AI 提供商")
        form = QFormLayout(provider_group)

        model_cell = QWidget()
        model_cell_layout = QVBoxLayout(model_cell)
        model_cell_layout.setContentsMargins(0, 0, 0, 0)
        model_cell_layout.setSpacing(6)
        self._model_search = QLineEdit()
        self._model_search.setPlaceholderText("搜索模型（输入即弹出匹配列表，回车选第一项）")
        self._model_search.setClearButtonEnabled(True)
        self._model_search.textChanged.connect(self._filter_model_list)
        self._model_search.returnPressed.connect(self._apply_first_filtered_model)
        model_cell_layout.addWidget(self._model_search)
        model_row = QHBoxLayout()
        self._model_combo = QComboBox()
        self._model_combo.setMaxVisibleItems(18)
        self._model_combo.setEditable(True)
        self._model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._model_combo.setMinimumWidth(280)
        self._model_combo.setToolTip("从当前 Base URL 拉取的模型列表；也可直接输入模型名")
        model_row.addWidget(self._model_combo, 1)
        self._refresh_models_btn = QPushButton("刷新列表")
        self._refresh_models_btn.setToolTip("向 Base URL 的 /models 请求可选模型")
        self._refresh_models_btn.clicked.connect(self._refresh_model_list)
        model_row.addWidget(self._refresh_models_btn)
        model_cell_layout.addLayout(model_row)
        form.addRow("模型 (model):", model_cell)
        self._model_status = QLabel("点「刷新列表」从 Base URL 加载可选模型")
        self._model_status.setWordWrap(True)
        self._model_status.setStyleSheet("color: #94a3b8; font-size: 11px;")
        form.addRow("", self._model_status)

        self._base_url_edit = QLineEdit()
        self._base_url_edit.editingFinished.connect(self._refresh_model_list)
        form.addRow("Base URL:", self._base_url_edit)

        api_key_row = QHBoxLayout()
        self._api_key_edit = QLineEdit()
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
        self._api_key_edit.setPlaceholderText("输入 API Key")
        api_key_row.addWidget(self._api_key_edit)
        self._show_key_btn = QPushButton("隐藏")
        self._show_key_btn.setCheckable(True)
        self._show_key_btn.setFixedWidth(52)
        self._show_key_btn.toggled.connect(self._toggle_api_key_visibility)
        api_key_row.addWidget(self._show_key_btn)
        form.addRow("API Key:", api_key_row)

        # 备用链路 Key：由主通道类型决定是否显示。
        self._glm_key_label = QLabel("GLM 备用 Key:")
        self._glm_key_edit = QLineEdit()
        self._glm_key_edit.setPlaceholderText("输入 GLM Key")
        self._glm_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(self._glm_key_label, self._glm_key_edit)
        self._base_url_edit.textChanged.connect(self._refresh_glm_key_row)

        self._thinking_check = QCheckBox("启用 Thinking")
        form.addRow("Thinking:", self._thinking_check)

        self._reasoning_effort_combo = QComboBox()
        self._reasoning_effort_combo.addItems(["low", "medium", "high", "max"])
        form.addRow("Reasoning Effort:", self._reasoning_effort_combo)

        self._api_key_help_btn = QPushButton("小白点这里！获取程序无限Token，无限分析")
        self._api_key_help_btn.setStyleSheet(
            "QPushButton { font-size: 13pt; font-weight: bold; "
            "padding: 8px 16px; }"
        )
        self._api_key_help_btn.clicked.connect(self._show_unlimited_token_info)
        form.addRow("", self._api_key_help_btn)

        self._agent_tutorial_btn = QPushButton("智能体使用教程及问题解决方法")
        self._agent_tutorial_btn.setToolTip(_AGENT_TUTORIAL_URL)
        self._agent_tutorial_btn.clicked.connect(self._open_agent_tutorial_url)
        form.addRow("", self._agent_tutorial_btn)

        root.addWidget(provider_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        if save_btn:
            save_btn.setText("保存")
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn:
            cancel_btn.setText("取消")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ── 加载 / 保存 ────────────────────────────────────────────────────────────

    def _model_text(self) -> str:
        return self._model_combo.currentText().strip()

    def _set_model_text(self, model: str) -> None:
        idx = self._model_combo.findText(model)
        if idx >= 0:
            self._model_combo.setCurrentIndex(idx)
        else:
            self._model_combo.setEditText(model)

    def _set_model_status(self, text: str, *, ok: bool | None) -> None:
        color = "#94a3b8" if ok is None else ("#22c55e" if ok else "#ef4444")
        self._model_status.setStyleSheet(f"color: {color}; font-size: 11px;")
        self._model_status.setText(text)

    def _models_for_display(self, *, current: str) -> list[str]:
        needle = self._model_search.text().strip().lower()
        if needle:
            pool = [m for m in self._all_models if needle in m.lower()]
        else:
            pool = list(self._all_models)
        if current and current not in pool:
            pool.insert(0, current)
        return pool

    def _update_model_completer(self, models: list[str]) -> None:
        completer = QCompleter(models, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._model_combo.setCompleter(completer)

    def _rebuild_model_combo_items(self, models: list[str], *, keep_text: str) -> None:
        self._model_combo.blockSignals(True)
        self._model_combo.clear()
        if models:
            self._model_combo.addItems(models)
        self._model_combo.blockSignals(False)
        self._set_model_text(keep_text)
        self._update_model_completer(models)

    def _sync_model_status_after_filter(self) -> None:
        if not self._all_models:
            return
        needle = self._model_search.text().strip()
        total = len(self._all_models)
        shown = self._model_combo.count()
        if needle:
            self._set_model_status(
                f"搜索「{needle}」：显示 {shown}/{total} 个模型",
                ok=shown > 0,
            )
        else:
            self._set_model_status(
                f"已加载 {total} 个模型；上方可搜索，下拉或手动输入均可。",
                ok=True,
            )

    def _schedule_model_popup(self) -> None:
        QTimer.singleShot(0, self._show_filtered_model_popup)

    def _show_filtered_model_popup(self) -> None:
        if self._model_combo.count() <= 0:
            return
        view = self._model_combo.view()
        if view is not None:
            view.setMinimumWidth(max(self._model_combo.width(), 360))
        self._model_combo.showPopup()

    def _filter_model_list(self, _text: str = "") -> None:
        current = self._model_text()
        pool = self._models_for_display(current=current)
        self._rebuild_model_combo_items(pool, keep_text=current)
        self._sync_model_status_after_filter()
        needle = self._model_search.text().strip()
        if needle and self._model_combo.count() > 0:
            self._schedule_model_popup()
        elif not needle:
            self._model_combo.hidePopup()

    def _apply_first_filtered_model(self) -> None:
        if self._model_combo.count() <= 0:
            return
        self._model_combo.setCurrentIndex(0)
        self._model_combo.showPopup()

    def _refresh_model_list(self) -> None:
        """Fill the model combo from the OpenAI-compatible /models endpoint."""
        current = self._model_text()
        self._refresh_models_btn.setEnabled(False)
        self._refresh_models_btn.setText("刷新中…")
        self._set_model_status("正在向 Base URL 拉取模型…", ok=None)
        QApplication.processEvents()
        try:
            models, err = list_openai_models(
                self._base_url_edit.text().strip(),
                self._api_key_edit.text().strip(),
            )
        finally:
            self._refresh_models_btn.setEnabled(True)
            self._refresh_models_btn.setText("刷新列表")

        self._all_models = list(models)
        if current and current not in self._all_models:
            self._all_models.insert(0, current)
        shown = self._models_for_display(current=current)
        self._rebuild_model_combo_items(shown, keep_text=current)
        if err and not models:
            self._set_model_status(err, ok=False)
            self._model_combo.setToolTip(err)
            return
        self._sync_model_status_after_filter()
        self._model_combo.setToolTip(
            f"已加载 {len(self._all_models)} 个模型，可用搜索框筛选"
        )
        self._model_combo.showPopup()

    def _load_values(self) -> None:
        p = self._settings.provider
        self._base_url_edit.setText(p.base_url)
        self._api_key_edit.setText(p.api_key)
        self._set_model_text(p.model)
        self._glm_key_edit.setText(str(getattr(p, "backup_glm_api_key", "") or ""))
        self._refresh_glm_key_row()
        self._thinking_check.setChecked(p.thinking)
        idx = self._reasoning_effort_combo.findText(p.reasoning_effort)
        if idx >= 0:
            self._reasoning_effort_combo.setCurrentIndex(idx)
        self._refresh_model_list()

    def _on_save(self) -> None:
        p = self._settings.provider
        model = self._model_text()
        base_url = self._base_url_edit.text().strip()
        api_key = self._api_key_edit.text().strip()

        # Explicit model aliases win over stale base_url (openclaw_wb before openclaw).
        if is_openclaw_wb_model(model) or should_use_workbuddy_provider(model, base_url):
            p.api_key = api_key
            err = self._apply_workbuddy_provider(preferred_model=model)
            if err:
                QMessageBox.warning(self, "WorkBuddy 配置异常", err)
                return
        elif is_openclaw_twc_model(model) or should_use_trae_cn_provider(model, base_url):
            p.api_key = api_key
            err = self._apply_trae_cn_provider(preferred_model=model)
            if err:
                QMessageBox.warning(self, "TRAE Work CN 配置异常", err)
                return
        elif is_openclaw_qc_model(model) or should_use_qoder_cn_provider(model, base_url):
            p.api_key = api_key
            err = self._apply_qoder_cn_provider(preferred_model=model)
            if err:
                QMessageBox.warning(self, "Qoder CN 配置异常", err)
                return
        elif is_openclaw_model(model) or should_use_qclaw_provider(model, base_url):
            p.api_key = api_key
            err = self._apply_qclaw_provider(preferred_model=model)
            if err:
                QMessageBox.warning(self, "QClaw 配置异常", err)
                return
        else:
            field_err = self._validate_provider_fields(model, base_url)
            if field_err:
                QMessageBox.warning(self, "AI 提供商配置有误", field_err)
                return
            p.model = model
            p.base_url = base_url
            p.api_key = api_key

        p.thinking = self._thinking_check.isChecked()
        p.reasoning_effort = self._reasoning_effort_combo.currentText()  # type: ignore[assignment]

        self._apply_glm_backup_key(p)

        save_settings(self._settings, SETTINGS_JSON_PATH)
        self.accept()

    def _refresh_glm_key_row(self) -> None:
        """GLM 备用 Key 在主通道为 SenseNova 或火山方舟时显示。"""
        from pa_agent.ai.glm_backup import is_glm_backup_eligible

        visible = is_glm_backup_eligible(self._base_url_edit.text().strip())
        self._glm_key_label.setVisible(visible)
        self._glm_key_edit.setVisible(visible)

    def _apply_glm_backup_key(self, p: Any) -> None:
        """保存 GLM Key，并同步维护 fallbacks 里的 glm-4-flash 条目。"""
        from pa_agent.ai.glm_backup import GLM_BASE_URL, GLM_MODEL, ensure_glm_fallback

        p.backup_glm_api_key = self._glm_key_edit.text().strip()
        if p.backup_glm_api_key:
            ensure_glm_fallback(p)
            return
        p.fallbacks = [
            fb for fb in (getattr(p, "fallbacks", None) or [])
            if not (str(getattr(fb, "model", "")) == GLM_MODEL
                    and str(getattr(fb, "base_url", "")) == GLM_BASE_URL)
        ]

    # ── 辅助 ──────────────────────────────────────────────────────────────────

    def focus_api_key_field(self) -> None:
        self._api_key_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self._api_key_edit.selectAll()

    def _toggle_api_key_visibility(self, checked: bool) -> None:
        if checked:
            self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self._show_key_btn.setText("显示")
        else:
            self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self._show_key_btn.setText("隐藏")

    def _apply_qclaw_provider(self, *, preferred_model: str = "") -> str | None:
        from pa_agent.ai.qclaw_connector import apply_qclaw_provider_to_settings
        return apply_qclaw_provider_to_settings(self._settings, preferred_model=preferred_model or None)

    def _apply_workbuddy_provider(self, *, preferred_model: str = "") -> str | None:
        from pa_agent.ai.workbuddy_connector import apply_workbuddy_provider_to_settings
        return apply_workbuddy_provider_to_settings(self._settings, preferred_model=preferred_model or None)

    def _apply_trae_cn_provider(self, *, preferred_model: str = "") -> str | None:
        from pa_agent.ai.trae_connector import apply_trae_cn_provider_to_settings
        return apply_trae_cn_provider_to_settings(self._settings, preferred_model=preferred_model or None)

    def _apply_qoder_cn_provider(self, *, preferred_model: str = "") -> str | None:
        from pa_agent.ai.qoder_connector import apply_qoder_cn_provider_to_settings
        return apply_qoder_cn_provider_to_settings(self._settings, preferred_model=preferred_model or None)

    @staticmethod
    def _validate_provider_fields(model: str, base_url: str) -> str | None:
        if is_openclaw_model(model) or should_use_qclaw_provider(model, base_url):
            return None
        if is_openclaw_wb_model(model) or should_use_workbuddy_provider(model, base_url):
            return None
        if is_openclaw_twc_model(model) or should_use_trae_cn_provider(model, base_url):
            return None
        if is_openclaw_qc_model(model) or should_use_qoder_cn_provider(model, base_url):
            return None
        if model.startswith(("http://", "https://")) and not base_url.startswith(("http://", "https://")):
            return (
                "「模型」与「Base URL」似乎填反了：\n"
                "• 模型应填模型名，如 deepseek-v4-pro 或 claude-sonnet-4-6\n"
                "• 使用 QClaw 时模型填 openclaw（或 openclaw/main）\n"
                "• 使用 WorkBuddy 时模型填 openclaw_wb\n"
                "• 使用 TRAE Work CN 时模型填 openclaw_twc\n"
                "• 使用 Qoder CN 时模型填 openclaw_qc\n"
                "• Base URL 应填接口地址，如 https://api.deepseek.com"
            )
        if base_url.startswith(("http://", "https://")):
            return None
        if not base_url:
            if detect_qclaw():
                return (
                    "请填写 Base URL，或使用 QClaw/WorkBuddy/TRAE Work CN/Qoder CN：\n"
                    "• 模型填 openclaw → QClaw\n"
                    "• 模型填 openclaw_wb → WorkBuddy\n"
                    "• 模型填 openclaw_twc → TRAE Work CN\n"
                    "• 模型填 openclaw_qc → Qoder CN"
                )
            if detect_workbuddy():
                return (
                    "请填写 Base URL，或使用 WorkBuddy/TRAE Work CN/Qoder CN：\n"
                    "• 模型填 openclaw_wb → WorkBuddy\n"
                    "• 模型填 openclaw_twc → TRAE Work CN\n"
                    "• 模型填 openclaw_qc → Qoder CN"
                )
            if detect_trae_cn():
                return (
                    "请填写 Base URL，或使用 TRAE Work CN/Qoder CN：\n"
                    "• 模型填 openclaw_twc → TRAE Work CN（保存时自动配置）\n"
                    "• 模型填 openclaw_qc → Qoder CN（保存时自动配置）"
                )
            if detect_qoder_cn():
                return (
                    "请填写 Base URL，或使用 Qoder CN：\n"
                    "• 模型填 openclaw_qc → Qoder CN（保存时自动配置）"
                )
            return "请填写 Base URL（API 接口地址）。"
        return (
            f"Base URL 不是有效网址（当前：{base_url}）。\n"
            "DeepSeek 示例：https://api.deepseek.com\n"
            "PackyAPI 示例：https://www.packyapi.com/v1\n"
            "QClaw：模型填 openclaw 后点保存（自动配置本地网关）\n"
            "WorkBuddy：模型填 openclaw_wb 后点保存（自动配置 WorkBuddy）\n"
            "TRAE Work CN：模型填 openclaw_twc 后点保存（自动配置 TRAE Work CN）\n"
            "Qoder CN：模型填 openclaw_qc 后点保存（自动配置 Qoder CN）"
        )

    def _show_unlimited_token_info(self) -> None:
        from PyQt6.QtWidgets import QDialog as _QDialog
        dlg = _QDialog(self)
        dlg.setWindowTitle("获取无限Token")
        from PyQt6.QtWidgets import QVBoxLayout as _VBox, QDialogButtonBox as _DBB
        layout = _VBox(dlg)
        label = QLabel(
            "获取无限Token方法需付费49.9元，付费后你将获得<br>"
            "Deepseek V4 Pro/GLM5.1/Kimi2.6等\"满血\"模型的无限分析方法<br>"
            "注意无限Token只支持使用这个分析软件<br>"
            "如果你愿意付费，请联系QQ：564020069（付费后提供远程协助部署安装服务）<br><br>"
            "如果你不愿意付费，你可以用自己的模型api，如果你不知道模型api是什么<br>"
            "可以直接跟龙虾说：<br>"
            "PA_Agent这个程序的模型api有什么作用，该怎么填？<br>"
            "请教我填上Deepseek官方的模型API接口"
        )
        label.setStyleSheet("font-size: 22pt;")
        layout.addWidget(label)
        bb = _DBB(_DBB.StandardButton.Ok)
        bb.accepted.connect(dlg.accept)
        layout.addWidget(bb)
        dlg.exec()

    def _open_agent_tutorial_url(self) -> None:
        QDesktopServices.openUrl(QUrl(_AGENT_TUTORIAL_URL))
