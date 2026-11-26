"""TDD spec: 盈亏比（RR）可配置化 + 提示词/代码同步.

背景
----
改造前 RR 是**三层硬编码**：
  ① ``util/trade_metrics.py`` 的模块常量 ``MIN_RISK_REWARD_RATIO`` / ``MAX_TP1_RISK_REWARD_RATIO``
  ② ``ai/prompt_assembler.py`` 的 ``_STAGE2_OUTPUT_CONTRACT`` 文本里手写 ``≥ 1.0``
  ③ ``config/settings.json`` **完全没有** RR 字段

风险：① 与 ② 互相独立，改一处 → 模型看到的标准与程序校验的标准脱节。

本文件锁定的契约
----------------
1. ``RiskSettings`` 提供 ``min_rr`` / ``max_tp1_rr``，默认 1.2 / 1.2（锁死 1.2 盈亏比）
2. ``min_risk_reward_ratio()`` / ``max_risk_reward_ratio()`` 可接收配置，缺省回退模块常量
3. **提示词中的 RR 数字来自配置**（改配置 → 提示词随之变化）
4. **防漂移**：提示词里出现的 RR 数字必须与代码常量一致（同一配置渲染）
5. ``validate_order_trade_metrics`` / ``widen_stop_for_tp1_rr_cap`` 接受配置
6. GUI「通用设置」暴露这两个字段

第 4 条是本改造的核心价值：把「两处独立硬编码」变成「单一来源」。
"""
from __future__ import annotations

import re

import pytest

from pa_agent.config.settings import RiskSettings, Settings
from pa_agent.util import trade_metrics as tm


# ── 1. 配置模型 ───────────────────────────────────────────────────────────────


def test_risk_settings_defaults_match_legacy_behaviour() -> None:
    """默认值锁定为 1.2 / 1.2（上限未设时跟随下限）。"""
    r = RiskSettings()
    assert r.min_rr == pytest.approx(1.2)
    assert r.effective_max_tp1_rr == pytest.approx(1.2), (
        "max_tp1_rr 未设置时应跟随 min_rr，得到 [1.2, 1.2]"
    )


def test_settings_has_risk_section() -> None:
    s = Settings()
    assert hasattr(s, "risk"), "Settings 必须新增 risk 段"
    assert isinstance(s.risk, RiskSettings)


def test_risk_settings_rejects_invalid_values() -> None:
    """下限必须 > 0；显式上限必须 >= 下限（否则合规区间为空）。"""
    with pytest.raises(Exception):
        RiskSettings(min_rr=0)
    with pytest.raises(Exception):
        RiskSettings(min_rr=-1)
    with pytest.raises(Exception):
        RiskSettings(min_rr=2.0, max_tp1_rr=1.0)


def test_max_tp1_follows_min_when_unset() -> None:
    """只调下限时，上限自动跟随——用户不必同时填两项。"""
    r = RiskSettings(min_rr=1.7)
    assert r.max_tp1_rr is None
    assert r.effective_max_tp1_rr == pytest.approx(1.7)


def test_risk_settings_accepts_legacy_and_custom() -> None:
    assert RiskSettings(min_rr=1.0, max_tp1_rr=1.5).max_tp1_rr == pytest.approx(1.5)
    assert RiskSettings(min_rr=1.5, max_tp1_rr=3.0).min_rr == pytest.approx(1.5)


# ── 2. 代码常量读配置 ─────────────────────────────────────────────────────────


def test_min_max_rr_read_config_when_provided() -> None:
    cfg = RiskSettings(min_rr=1.5, max_tp1_rr=2.5)
    assert tm.min_risk_reward_ratio(risk_settings=cfg) == pytest.approx(1.5)
    assert tm.max_risk_reward_ratio(risk_settings=cfg) == pytest.approx(2.5)


def test_min_max_rr_fall_back_to_module_constants() -> None:
    """不传配置时保持旧行为（模块常量），避免破坏既有调用点。"""
    assert tm.min_risk_reward_ratio() == pytest.approx(tm.MIN_RISK_REWARD_RATIO)
    assert tm.max_risk_reward_ratio() == pytest.approx(tm.MAX_TP1_RISK_REWARD_RATIO)


def test_decision_stance_still_accepted_for_compat() -> None:
    """旧的 decision_stance 位置参数不能失效（既有调用点传它）。"""
    assert tm.min_risk_reward_ratio("aggressive") == pytest.approx(tm.MIN_RISK_REWARD_RATIO)
    assert tm.min_risk_reward_ratio("aggressive", risk_settings=RiskSettings(min_rr=1.7)) == pytest.approx(1.7)


# ── 3. 扩止损使用配置目标 ─────────────────────────────────────────────────────


def test_widen_stop_respects_configured_cap() -> None:
    """配置上限 1.5 时，RR=3 的止损应扩到 RR≈1.5，而非旧行为的 1.0。"""
    # 做多 entry=100, tp=110 → reward=10
    # 旧行为(cap=1.0): stop=90 (risk=10, rr=1.0)
    # 新行为(cap=1.5): stop≈93.33 (risk≈6.67, rr≈1.5)
    widened = tm.widen_stop_for_tp1_rr_cap(
        100.0, 110.0, 99.0, "做多", tick=0.01,
        risk_settings=RiskSettings(min_rr=1.0, max_tp1_rr=1.5),
    )
    assert widened is not None
    rr = tm.compute_risk_reward(100.0, 110.0, widened, "做多")
    assert rr is not None
    assert rr["ratio"] <= 1.5 + 1e-6
    assert rr["ratio"] > 1.0, "配置上限 1.5 时不应再压到 1.0"


def test_widen_stop_default_behaviour_unchanged() -> None:
    """不传配置时，压到模块常量上限（当前 1.2）。"""
    widened = tm.widen_stop_for_tp1_rr_cap(100.0, 110.0, 99.0, "做多", tick=0.01)
    rr = tm.compute_risk_reward(100.0, 110.0, widened, "做多")
    assert rr is not None
    assert rr["ratio"] <= tm.MAX_TP1_RISK_REWARD_RATIO + 1e-6


def test_validate_order_trade_metrics_accepts_risk_settings() -> None:
    """上限配置为 2.0 时，RR=1.8 的方案应被判合规（默认 cap 会报超上限）。"""
    decision = {
        "order_type": "限价单",
        "order_direction": "做多",
        "entry_price": 100.0,
        "stop_loss_price": 94.5,      # risk=5.5
        "take_profit_price": 109.9,   # reward=9.9 → RR=1.8
        "take_profit_price_2": 115.0,
        "estimated_win_rate": 60,
    }
    errs_default = tm.validate_order_trade_metrics(
        dict(decision), apply_rr_cap_adjustment=False
    )
    assert any("exceeds maximum" in e for e in errs_default), (
        f"默认 cap={tm.MAX_TP1_RISK_REWARD_RATIO} 时 RR=1.8 应报超上限"
    )

    errs_wide = tm.validate_order_trade_metrics(
        dict(decision), apply_rr_cap_adjustment=False,
        risk_settings=RiskSettings(min_rr=1.0, max_tp1_rr=2.0),
    )
    assert not any("exceeds maximum" in e for e in errs_wide), (
        "cap=2.0 时 RR=1.8 不应报超上限"
    )


# ── 4. 提示词与配置同步（核心） ───────────────────────────────────────────────


def _render_stage2_contract(cfg: RiskSettings | None = None) -> str:
    from pa_agent.ai.prompt_assembler import render_stage2_output_contract

    return render_stage2_output_contract(risk_settings=cfg)


def test_prompt_contract_contains_configured_min_rr() -> None:
    """改配置 → 提示词里的下限随之变化（不再硬编码 1.0）。"""
    text = _render_stage2_contract(RiskSettings(min_rr=1.6, max_tp1_rr=2.4))
    assert "1.6" in text, "提示词应出现配置的下限 1.6"


def test_prompt_contract_default_keeps_one() -> None:
    text = _render_stage2_contract()
    assert "1.2" in text


def test_prompt_contract_has_no_stale_rr_literals() -> None:
    """防漂移：渲染后的文本不得残留未替换的占位符。"""
    text = _render_stage2_contract(RiskSettings(min_rr=1.25, max_tp1_rr=2.75))
    assert "__RR_MIN__" not in text
    assert "__RR_MAX_TP1__" not in text


def test_prompt_rr_numbers_match_code_constants() -> None:
    """核心不变量：提示词里声明的 RR 数字 == 校验器实际使用的阈值。

    这是把「两处独立硬编码」合并为「单一来源」的验证。
    注意：契约文本里还有 ``≥65%``（K 线实体比阈值）等**非 RR** 数字，
    因此必须把提取范围限定到含「盈亏比」的那一行，否则会误匹配。
    """
    cfg = RiskSettings(min_rr=1.75, max_tp1_rr=2.25)
    text = _render_stage2_contract(cfg)

    # 代码侧实际生效值
    code_min = tm.min_risk_reward_ratio(risk_settings=cfg)
    code_max = tm.max_risk_reward_ratio(risk_settings=cfg)

    rr_lines = [ln for ln in text.splitlines() if "盈亏比" in ln and "≥" in ln]
    assert rr_lines, "契约里应有含「盈亏比」与「≥」的行"

    minors = [
        float(m)
        for ln in rr_lines
        for m in re.findall(r"≥\s*\*{0,2}\s*([0-9]+(?:\.[0-9]+)?)\s*\*{0,2}", ln)
    ]
    assert minors, f"未能从这些行提取下限：{rr_lines}"
    assert minors[0] == pytest.approx(code_min), (
        f"提示词下限 {minors[0]} 与代码 {code_min} 不一致"
    )

    # 上限出现在 “RR>2.25” 形式的描述里
    assert _fmt_like(code_max) in text, f"提示词应出现配置上限 {code_max:g}"


def _fmt_like(value: float) -> str:
    """与 prompt_assembler._fmt_rr 相同的格式化口径。"""
    v = float(value)
    if abs(v - round(v)) < 1e-9:
        return f"{v:.1f}"
    return f"{v:g}"


def test_stage2_prompt_uses_configured_rr_end_to_end() -> None:
    """端到端：build_stage2 生成的 prompt 必须带上配置的 RR 数字。"""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from pa_agent.ai.prompt_assembler import PromptAssembler
    from pa_agent.config.paths import PROMPT_DIR
    from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame

    n = 30
    bars = tuple(
        KlineBar(
            seq=i + 1, ts_open=float(1000 - i), open=2000.0, high=2010.0,
            low=1990.0, close=2005.0, volume=1.0, closed=True,
        )
        for i in range(n)
    )
    frame = KlineFrame(
        symbol="TEST", timeframe="1d", bars=bars,
        indicators=IndicatorBundle(ema20=tuple([2000.0] * n), atr14=tuple([10.0] * n)),
        snapshot_ts_local_ms=1,
    )
    asm = PromptAssembler(
        prompt_dir=PROMPT_DIR,
        prompt_settings=None,
        risk_settings=RiskSettings(min_rr=1.8, max_tp1_rr=2.6),
    )
    msgs = asm.build_stage2(
        frame,
        {"cycle_position": "trading_range", "direction": "bullish",
         "detected_patterns": [], "gate_result": "proceed"},
        ["震荡区间交易策略.txt"],
        [],
    )
    joined = "\n".join(m.get("content", "") for m in msgs)
    assert "1.8" in joined, "阶段二 prompt 应含配置下限 1.8"
    assert "2.6" in joined, "阶段二 prompt 应含配置上限 2.6"


# ── 5. GUI 暴露 ───────────────────────────────────────────────────────────────


def test_general_settings_dialog_exposes_rr_fields() -> None:
    """「通用设置」对话框必须提供盈亏比配置控件。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from pa_agent.gui.general_settings_dialog import GeneralSettingsDialog

    app = QApplication.instance() or QApplication([])
    s = Settings()
    dlg = GeneralSettingsDialog(s)
    assert hasattr(dlg, "_rr_min_spin"), "缺少盈亏比下限控件"
    assert hasattr(dlg, "_rr_max_spin"), "缺少盈亏比上限控件"
    # 默认值应与配置一致
    assert dlg._rr_min_spin.value() == pytest.approx(1.2)
    assert dlg._rr_max_spin.value() == pytest.approx(1.2)
    dlg.deleteLater()


def test_general_settings_dialog_persists_rr_fields() -> None:
    """GUI 保存后，配置对象必须带上新值。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    from pa_agent.gui.general_settings_dialog import GeneralSettingsDialog

    app = QApplication.instance() or QApplication([])
    s = Settings()
    dlg = GeneralSettingsDialog(s)
    dlg._rr_min_spin.setValue(1.4)
    dlg._rr_max_spin.setValue(2.2)
    dlg._on_save()
    assert s.risk.min_rr == pytest.approx(1.4)
    assert s.risk.max_tp1_rr == pytest.approx(2.2)


# ── 6. 配置持久化 ─────────────────────────────────────────────────────────────


def test_risk_settings_round_trip(tmp_path) -> None:
    from pa_agent.config.settings import load_settings, save_settings

    p = tmp_path / "settings.json"
    s = Settings()
    s.risk = RiskSettings(min_rr=1.3, max_tp1_rr=2.1)
    save_settings(s, p)
    back = load_settings(p)
    assert back.risk.min_rr == pytest.approx(1.3)
    assert back.risk.max_tp1_rr == pytest.approx(2.1)


def test_missing_risk_section_uses_defaults(tmp_path) -> None:
    """旧 settings.json 没有 risk 段时，必须回退默认值（向后兼容）。"""
    import json

    from pa_agent.config.settings import load_settings

    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"provider": {"model": "x"}}, ensure_ascii=False), encoding="utf-8")
    s = load_settings(p)
    assert s.risk.min_rr == pytest.approx(1.2)
    assert s.risk.effective_max_tp1_rr == pytest.approx(1.2)
