"""Formula-card indicators used instead of Stage 2 playbook text."""
from __future__ import annotations

from pa_agent.ai.pa_indicators import (
    compute_pa_formula_snapshot,
    render_bar_signal_card,
    render_pa_formula_card,
    render_stage1_diagnosis_card,
)
from pa_agent.ai.prompt_assembler import stage2_prompt_txt_files
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame


def test_stage1_diagnosis_card_keeps_decision_tree() -> None:
    text = render_stage1_diagnosis_card()
    assert "tight_channel" in text
    assert "extreme_tr" in text
    assert "cycle_position=spike" in text
    assert len(text) < 2500


def test_bar_signal_card_points_at_geometry_columns() -> None:
    text = render_bar_signal_card()
    assert "outside_bull" in text
    assert "20GB" in text
    assert "禁止改写" in text


def _frame(bars: tuple[KlineBar, ...], *, ema: float) -> KlineFrame:
    n = len(bars)
    return KlineFrame(
        symbol="XAUUSD",
        timeframe="15m",
        bars=bars,
        indicators=IndicatorBundle(
            ema20=tuple(ema for _ in range(n)),
            atr14=tuple(1.0 for _ in range(n)),
        ),
        snapshot_ts_local_ms=1,
    )


def _bars(n: int, *, low: float, high: float, close: float) -> tuple[KlineBar, ...]:
    return tuple(
        KlineBar(
            seq=i + 1,
            ts_open=float(n - i),
            open=close,
            high=high,
            low=low,
            close=close,
            volume=1,
        )
        for i in range(n)
    )


def test_twenty_gb_and_always_in_long() -> None:
    frame = _frame(_bars(22, low=101.0, high=103.0, close=102.0), ema=100.0)
    snap = compute_pa_formula_snapshot(frame)
    assert snap.ema_gap_count >= 20
    assert snap.twenty_gb is True
    assert snap.always_in == "ail"
    text = render_pa_formula_card(snap)
    assert "20GB" in text
    assert "AIL" in text
    assert "禁止重算" in text


def test_not_twenty_gb_when_price_touches_ema() -> None:
    frame = _frame(_bars(8, low=99.0, high=101.0, close=100.0), ema=100.0)
    snap = compute_pa_formula_snapshot(frame)
    assert snap.twenty_gb is False
    assert snap.always_in == "mixed"


def test_formula_card_omits_strategy_txts() -> None:
    routed = ["上涨通道分析识别.txt", "上涨通道交易策略.txt"]
    files = stage2_prompt_txt_files(routed, direction="bullish", use_formula_card=True)
    assert files == ["提示词大纲_人设与思维方式.txt", "二元决策.txt"]
    assert "文件17-止损和止盈与仓位管理.txt" not in files
    assert "上涨通道交易策略.txt" not in files


def test_full_library_overrides_formula_card_file_list() -> None:
    files = stage2_prompt_txt_files(
        ["上涨通道交易策略.txt"],
        use_formula_card=True,
        load_full_strategy_library=True,
    )
    assert "上涨通道交易策略.txt" in files
    assert "文件17-止损和止盈与仓位管理.txt" in files
