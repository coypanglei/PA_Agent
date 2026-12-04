from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from pa_agent.ai.prompt_assembler import PromptAssembler
from pa_agent.config.settings import PromptSettings
from pa_agent.data.base import IndicatorBundle, KlineBar, KlineFrame
from pa_agent.records.schema import AnalysisRecord, RecordMeta


def _make_frame(n: int = 30) -> KlineFrame:
    bars = tuple(
        KlineBar(
            seq=i + 1,
            ts_open=float(1_700_000_000 - i * 900),
            open=2600.0,
            high=2610.0,
            low=2590.0,
            close=2605.0,
            volume=1000.0,
            closed=True,
        )
        for i in range(n)
    )
    return KlineFrame(
        symbol="XAUUSD",
        timeframe="15m",
        bars=bars,
        indicators=IndicatorBundle(
            ema20=tuple(2600.0 for _ in bars),
            atr14=tuple(5.0 for _ in bars),
        ),
        snapshot_ts_local_ms=1_700_000_000_000,
    )


@pytest.fixture()
def assembler(tmp_path: Path) -> PromptAssembler:
    for fname in (
        "提示词大纲_人设与思维方式.txt",
        "二元决策.txt",
        "市场诊断框架.txt",
        "文件16-K线信号识别.txt",
    ):
        (tmp_path / fname).write_text(f"# stub {fname}\n", encoding="utf-8")
    exp = MagicMock()
    exp.load_for_stage1.return_value = []
    ps = PromptSettings(stage1_use_diagnosis_card=True, stage1_inject_pattern_briefs=False, stage1_window_bars=15)
    return PromptAssembler(tmp_path, exp, prompt_settings=ps)


def test_build_stage1_delta_two_messages_only(assembler: PromptAssembler) -> None:
    frame = _make_frame()
    prev = AnalysisRecord(
        meta=RecordMeta(
            timestamp_local_iso="",
            timestamp_local_ms=0,
            symbol="XAUUSD",
            timeframe="15m",
            bar_count=29,
            ai_provider={},
        ),
        kline_data=[],
        htf_text="",
        stage1_messages=[],
        stage1_response=None,
        stage1_diagnosis={"cycle_position": "trading_range", "gate_result": "proceed", "direction": "neutral"},
        stage2_messages=[],
        stage2_response=None,
        stage2_decision=None,
        strategy_files_used=[],
        experience_loaded=[],
        exception=None,
        usage_total={},
    )
    msgs = assembler.build_stage1_delta(frame, prev, 1)
    assert len(msgs) == 2
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"
    assert "delta 模式" in msgs[1]["content"]
    assert "上轮程序态" in msgs[1]["content"]
    inc = assembler.build_incremental_stage1(frame, prev, 1)
    assert len(inc) == 4
    user_len_delta = len(msgs[1]["content"])
    user_len_cont = sum(len(m["content"]) for m in inc if m["role"] == "user")
    assert user_len_delta < user_len_cont


def test_build_stage1_delta_chains_when_prior_messages_exist(assembler: PromptAssembler) -> None:
    frame = _make_frame()
    full_user = assembler._build_stage1_delta_user_prompt(frame, _prev_record_stub(), 1)
    prev = AnalysisRecord(
        meta=RecordMeta(
            timestamp_local_iso="",
            timestamp_local_ms=0,
            symbol="XAUUSD",
            timeframe="15m",
            bar_count=29,
            ai_provider={},
        ),
        kline_data=[],
        htf_text="",
        stage1_messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": full_user},
            {"role": "assistant", "content": '{"gate_result":"proceed"}'},
        ],
        stage1_response={"content": '{"gate_result":"proceed"}'},
        stage1_diagnosis={"cycle_position": "trading_range", "gate_result": "proceed"},
        stage2_messages=[],
        stage2_response=None,
        stage2_decision=None,
        strategy_files_used=[],
        experience_loaded=[],
        exception=None,
        usage_total={},
    )
    from pa_agent.config.settings import AIProviderSettings

    prov = AIProviderSettings(base_url="http://127.0.0.1:8326/v1", model="test", api_key="k")
    chained = assembler.build_stage1_delta(
        frame,
        prev,
        1,
        provider_settings=prov,
        use_prefix_chain=True,
        context_warn_pct=99999999.0,
    )
    assert len(chained) >= 4
    assert chained[-1]["role"] == "user"
    assert "同对话续轮" in chained[-1]["content"]
    assert "市场诊断框架" not in chained[-1]["content"]
    assert len(chained[-1]["content"]) < len(full_user) // 2


def _prev_record_stub() -> AnalysisRecord:
    return AnalysisRecord(
        meta=RecordMeta(
            timestamp_local_iso="",
            timestamp_local_ms=0,
            symbol="XAUUSD",
            timeframe="15m",
            bar_count=29,
            ai_provider={},
        ),
        kline_data=[],
        htf_text="",
        stage1_messages=[],
        stage1_response=None,
        stage1_diagnosis={"cycle_position": "trading_range", "gate_result": "proceed"},
        stage2_messages=[],
        stage2_response=None,
        stage2_decision=None,
        strategy_files_used=[],
        experience_loaded=[],
        exception=None,
        usage_total={},
    )

def test_build_stage1_delta_resets_chain_at_message_cap(assembler: PromptAssembler) -> None:
    from pa_agent.config.settings import AIProviderSettings

    frame = _make_frame()
    full_user = assembler._build_stage1_delta_user_prompt(frame, _prev_record_stub(), 1)
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(6):  # 6 user/assistant turns -> 13 messages
        msgs.append({"role": "user", "content": full_user if i == 0 else f"turn {i}"})
        msgs.append({"role": "assistant", "content": '{"gate_result":"proceed"}'})
    prev = _prev_record_stub().model_copy(
        update={
            "stage1_messages": msgs,
            "stage1_response": {"content": '{"gate_result":"proceed"}'},
            "stage1_diagnosis": {"cycle_position": "trading_range", "gate_result": "proceed"},
        }
    )
    prov = AIProviderSettings(base_url="http://127.0.0.1:8326/v1", model="test", api_key="k")
    kw = dict(provider_settings=prov, use_prefix_chain=True, context_warn_pct=99999999.0)

    uncapped = assembler.build_stage1_delta(frame, prev, 1, max_chain_messages=0, **kw)
    assert len(uncapped) == len(msgs) + 1  # chained onto the whole history

    capped = assembler.build_stage1_delta(frame, prev, 1, max_chain_messages=12, **kw)
    assert len(capped) == 2  # fresh system + full user, no inherited history
    assert capped[0]["role"] == "system" and capped[1]["role"] == "user"

    under_cap = assembler.build_stage1_delta(frame, prev, 1, max_chain_messages=40, **kw)
    assert len(under_cap) == len(msgs) + 1
