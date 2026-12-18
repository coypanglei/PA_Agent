"""Prompt assembler for Stage 1 (diagnosis) and Stage 2 (decision)."""
from __future__ import annotations

import datetime
import functools
import json
import logging
import math
from pathlib import Path
from typing import Any

from pa_agent.ai.decision_stance import build_decision_stance_guidance, normalize_stance
from pa_agent.ai.incremental_shift import shift_kline_refs, shift_kline_refs_in_text
from pa_agent.ai.pattern_routing import (
    STAGE1_DETECTED_PATTERNS_GUIDE,
    STAGE1_PATTERN_BRIEFS_BLOCK,
)
from pa_agent.ai.kline_features import bar_candle_direction_label, compute_kline_geometry_features
from pa_agent.ai.market_features import (
    compute_simple_market_features,
    inject_market_features_section,
    render_simple_market_features,
)
from pa_agent.ai.prompt_contracts import (
    _KLINE_INDICATOR_NOTE as _KLINE_INDICATOR_NOTE,
    _LANGUAGE_ZH_RULE as _LANGUAGE_ZH_RULE,
    _PA_TERMINOLOGY_ZH as _PA_TERMINOLOGY_ZH,
    _STAGE2_API_TASK_RULE as _STAGE2_API_TASK_RULE,
    _OPENCLAW_AGENT_NO_TOOLS_RULE as _OPENCLAW_AGENT_NO_TOOLS_RULE,
    _THINKING_CONTENT_OUTPUT_RULE as _THINKING_CONTENT_OUTPUT_RULE,
    _STAGE1_TAIL_REMINDER as _STAGE1_TAIL_REMINDER,
    _INCREMENTAL_OUTPUT_HARD_RULES as _INCREMENTAL_OUTPUT_HARD_RULES,
    _MARKET_FEATURES_AUTHORITY_NOTE as _MARKET_FEATURES_AUTHORITY_NOTE,
    _STAGE2_TAIL_REMINDER_CORE as _STAGE2_TAIL_REMINDER_CORE,
    _STAGE2_TAIL_REMINDER_NEXT_CYCLE_RULE as _STAGE2_TAIL_REMINDER_NEXT_CYCLE_RULE,
    _STAGE2_TAIL_REMINDER_FOOTER as _STAGE2_TAIL_REMINDER_FOOTER,
    _stage2_tail_reminder as _stage2_tail_reminder,
    _STAGE2_TAIL_REMINDER as _STAGE2_TAIL_REMINDER,
    _STAGE1_OUTPUT_REMINDER as _STAGE1_OUTPUT_REMINDER,
    _STAGE2_OUTPUT_CONTRACT as _STAGE2_OUTPUT_CONTRACT,
    _RR_MIN_PLACEHOLDER as _RR_MIN_PLACEHOLDER,
    _RR_MAX_TP1_PLACEHOLDER as _RR_MAX_TP1_PLACEHOLDER,
    _fmt_rr as _fmt_rr,
    render_stage2_output_contract as render_stage2_output_contract,
    _stage1_output_reminder_for_mode as _stage1_output_reminder_for_mode,
    _NEXT_BAR_PREDICTION_INSTRUCTION as _NEXT_BAR_PREDICTION_INSTRUCTION,
    _NEXT_BAR_DISABLED_NOTE as _NEXT_BAR_DISABLED_NOTE,
    _PREDICTIONS_BOTH_DISABLED_NOTE as _PREDICTIONS_BOTH_DISABLED_NOTE,
    _build_stage2_prediction_blocks as _build_stage2_prediction_blocks,
    _build_next_cycle_prediction_instruction as _build_next_cycle_prediction_instruction,
    _NEXT_CYCLE_PREDICTION_INSTRUCTION as _NEXT_CYCLE_PREDICTION_INSTRUCTION,
)
from pa_agent.data.base import KlineFrame
from pa_agent.data.datetime_ts import format_epoch_for_display
from pa_agent.records.schema import AnalysisRecord

logger = logging.getLogger(__name__)

# txt files merged into each stage prompt (order preserved)
COMMON_SYSTEM_STAGE1_TXT_FILES: tuple[str, ...] = (
    "提示词大纲_人设与思维方式.txt",
    "二元决策.txt",           # unified with Stage 2 for prefix caching; §0–§2 gate subset is included
)
COMMON_SYSTEM_STAGE2_TXT_FILES: tuple[str, ...] = (
    "提示词大纲_人设与思维方式.txt",
    "二元决策.txt",
)
# Back-compat alias for UI helpers that list “common” files (Stage 2 full tree).
COMMON_SYSTEM_PROMPT_TXT_FILES: tuple[str, ...] = COMMON_SYSTEM_STAGE2_TXT_FILES

# Process-wide system prompt cache: DeepSeek KV hits need byte-identical prefixes
# across PromptAssembler instances that share the same prompt directory.
_SYSTEM_PROMPT_CACHE: dict[str, str] = {}

STAGE1_TASK_PROMPT_TXT_FILES: tuple[str, ...] = (
    "市场诊断框架.txt",
    "文件16-K线信号识别.txt",
)

_CHANNEL_FILE_GROUPS: dict[str, tuple[str, ...]] = {
    "bullish": (
        "上涨通道分析识别.txt",
        "上涨通道交易策略.txt",
    ),
    "bearish": (
        "下跌通道分析识别.txt",
        "下跌通道交易策略.txt",
    ),
}
_SPIKE_FILE_GROUPS: dict[str, tuple[str, ...]] = {
    "bullish": (
        "极速上涨分析识别.txt",
        "极速上涨交易策略.txt",
    ),
    "bearish": (
        "极速下跌分析识别.txt",
        "极速下跌交易策略.txt",
    ),
}

STAGE2_BASE_PROMPT_TXT_FILES: tuple[str, ...] = (
    "逐棒分析检查单.txt",
    "文件16-K线信号识别.txt",
    "文件17-止损和止盈与仓位管理.txt",
    "文件23-MeasuredMove与结构目标.txt",
)

STAGE2_FULL_STRATEGY_PROMPT_TXT_FILES: tuple[str, ...] = (
    "上涨通道分析识别.txt",
    "上涨通道交易策略.txt",
    "下跌通道分析识别.txt",
    "下跌通道交易策略.txt",
    "极速上涨分析识别.txt",
    "极速上涨交易策略.txt",
    "极速下跌分析识别.txt",
    "极速下跌交易策略.txt",
    "震荡区间分析识别.txt",
    "震荡区间交易策略.txt",
    "文件13-窄通道与宽通道策略.txt",
    "文件14-楔形形态分析交易.txt",
    "文件15-二次入场机会.txt",
    "文件18-突破失败与突破测试.txt",
    "文件19-H1H2-L1L2计数.txt",
    "文件20-AlwaysIn与20GB.txt",
    "文件21-铁丝网与无交易环境.txt",
    "文件22-信号失败后的磁力位.txt",
    "文件24-最终旗形与趋势末端.txt",
    "文件25-主要趋势反转MTR.txt",
    "文件27-三角形与收敛形态.txt",
    "文件28-双重顶底与微型结构.txt",
)


def _fmt_feature(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.3f}"


def stage1_prompt_txt_files(
    *,
    use_diagnosis_card: bool = False,
    use_branch_table: bool = False,
) -> list[str]:
    """Return ordered .txt filenames injected in the Stage 1 prompt."""
    task = [
        name
        for name in STAGE1_TASK_PROMPT_TXT_FILES
        if not (use_diagnosis_card and name in {"市场诊断框架.txt", "文件16-K线信号识别.txt"})
    ]
    common = [
        name
        for name in COMMON_SYSTEM_STAGE1_TXT_FILES
        if not (use_branch_table and name == "二元决策.txt")
    ]
    return [*common, *task]


def _directional_channel_files(direction: str) -> list[str]:
    key = str(direction or "").strip().lower()
    if key in _CHANNEL_FILE_GROUPS:
        return list(_CHANNEL_FILE_GROUPS[key])
    return []


def stage2_user_task_txt_files(
    strategy_files: list[str] | None = None,
    *,
    direction: str = "",
    load_full_strategy_library: bool = False,
) -> list[str]:
    """Return .txt filenames loaded into the Stage 2 user turn only."""
    routed = [f for f in (strategy_files or []) if f]
    if load_full_strategy_library:
        core = [*STAGE2_FULL_STRATEGY_PROMPT_TXT_FILES, *STAGE2_BASE_PROMPT_TXT_FILES]
    else:
        dir_key = str(direction or "").strip().lower()
        opposite = (
            _CHANNEL_FILE_GROUPS.get("bearish", ())
            if dir_key == "bullish"
            else _CHANNEL_FILE_GROUPS.get("bullish", ())
            if dir_key == "bearish"
            else ()
        )
        opposite_spike = (
            _SPIKE_FILE_GROUPS.get("bearish", ())
            if dir_key == "bullish"
            else _SPIKE_FILE_GROUPS.get("bullish", ())
            if dir_key == "bearish"
            else ()
        )
        skip = frozenset((*opposite, *opposite_spike))
        core = [
            f
            for f in routed
            if f not in skip
        ]
        core.extend(STAGE2_BASE_PROMPT_TXT_FILES)
    return list(dict.fromkeys([*core]))


def stage2_prompt_txt_files(
    strategy_files: list[str] | None = None,
    *,
    direction: str = "",
    load_full_strategy_library: bool = False,
    use_formula_card: bool = False,
    use_branch_table: bool = False,
) -> list[str]:
    """Return all .txt files relevant to Stage 2 (system common + user task), for UI/debug."""
    common = [
        name
        for name in COMMON_SYSTEM_STAGE2_TXT_FILES
        if not (use_branch_table and name == "二元决策.txt")
    ]
    if use_formula_card and not load_full_strategy_library:
        return common
    return [
        *common,
        *stage2_user_task_txt_files(
            strategy_files,
            direction=direction,
            load_full_strategy_library=load_full_strategy_library,
        ),
    ]


# ── PromptAssembler ────────────────────────────────────────────────────────────

class PromptAssembler:
    """Builds message lists for Stage 1 and Stage 2 API calls."""

    def __init__(
        self,
        prompt_dir: Path,
        experience_reader: Any = None,
        *,
        prompt_settings: Any = None,
        risk_settings: Any = None,
    ) -> None:
        self._prompt_dir = prompt_dir
        self._experience_reader = experience_reader
        self._prompt_settings = prompt_settings
        self._risk_settings = risk_settings
        self._txt_cache: dict[str, str] = {}

    def _load_full_strategy_library(self) -> bool:
        cfg = self._prompt_settings
        if cfg is None:
            return False
        return bool(getattr(cfg, "stage2_load_full_strategy_library", False))

    def _use_diagnosis_card(self) -> bool:
        """Default Stage 1 path: short diagnosis card, not the full framework txt."""
        cfg = self._prompt_settings
        if cfg is None:
            return True
        return bool(getattr(cfg, "stage1_use_diagnosis_card", True))

    def _use_binary_decision_card(self) -> bool:
        cfg = self._prompt_settings
        if cfg is None:
            return True
        return bool(getattr(cfg, "use_binary_decision_card", True))

    def _stage1_framework_parts(self) -> list[str]:
        if self._use_diagnosis_card():
            from pa_agent.ai.pa_indicators import (
                render_bar_signal_card,
                render_stage1_diagnosis_card,
            )

            names = [
                name
                for name in STAGE1_TASK_PROMPT_TXT_FILES
                if name not in {"市场诊断框架.txt", "文件16-K线信号识别.txt"}
            ]
            return [
                render_stage1_diagnosis_card(),
                render_bar_signal_card(),
                *(self._load(name) for name in names),
            ]
        return [self._load(name) for name in STAGE1_TASK_PROMPT_TXT_FILES]

    def _use_formula_card(self) -> bool:
        """Default Stage 2 path: formula card, no strategy playbook .txt files."""
        if self._load_full_strategy_library():
            return False
        cfg = self._prompt_settings
        if cfg is None:
            return True
        return bool(getattr(cfg, "stage2_use_formula_card", True))

    def _market_state_compact_json(self) -> bool:
        cfg = self._prompt_settings
        if cfg is None:
            return True
        return bool(getattr(cfg, "market_state_compact_json", True))

    def _dedupe_caps_with_market_state(self) -> bool:
        cfg = self._prompt_settings
        if cfg is None:
            return True
        return bool(getattr(cfg, "stage2_dedupe_caps_with_market_state", True))

    # ── Process-level system-prompt cache ────────────────────────────────────
    # DeepSeek KV Cache hits require the *prefix* of consecutive requests to
    # be byte-identical.  System prompts are fully static (persona + txt files)
    # and never change during a session, so we cache them at the process level.
    # Stage 1 and Stage 2 share one system blob so S1→S2 prefix matches.

    @functools.cached_property
    def _shared_system_prompt(self) -> str:
        """Shared Stage 1/2 system prompt (cached for this instance)."""
        return self._get_shared_system_prompt()

    def _get_shared_system_prompt(self) -> str:
        key = f"{self._prompt_dir.resolve()}|branch_card={int(self._use_binary_decision_card())}"
        cached = _SYSTEM_PROMPT_CACHE.get(key)
        if cached is not None:
            return cached
        built = self._build_shared_system_prompt_inner()
        _SYSTEM_PROMPT_CACHE[key] = built
        return built

    def _build_stage1_system_prompt(self) -> str:
        """Return cached shared system prompt."""
        return self._shared_system_prompt

    def _build_stage2_system_prompt(self) -> str:
        """Return cached shared system prompt (byte-identical to Stage 1)."""
        return self._shared_system_prompt

    def _build_shared_system_prompt_inner(self) -> str:
        """Persona + full binary decision tree (both stages)."""
        system_parts = [
            _LANGUAGE_ZH_RULE,
            _PA_TERMINOLOGY_ZH,
            _OPENCLAW_AGENT_NO_TOOLS_RULE,
            _THINKING_CONTENT_OUTPUT_RULE,
        ]
        names = [
            name
            for name in COMMON_SYSTEM_PROMPT_TXT_FILES
            if not (self._use_binary_decision_card() and name == "二元决策.txt")
        ]
        system_parts.extend(self._load(name) for name in names)
        if self._use_binary_decision_card():
            from pa_agent.ai.decision_tree import render_binary_decision_branch_table

            system_parts.append(
                render_binary_decision_branch_table(self._prompt_dir / "二元决策.txt")
            )
        return "\n\n---\n\n".join(p for p in system_parts if p)

    # ── File loading ──────────────────────────────────────────────────────────

    def _load(self, filename: str) -> str:
        """Load a prompt file by name. Returns empty string on error."""
        if filename in self._txt_cache:
            return self._txt_cache[filename]
        path = self._prompt_dir / filename
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error("Failed to load prompt file %s: %s", filename, exc)
            content = f"[ERROR: could not load {filename}]"
        self._txt_cache[filename] = content
        return content

    # ── K-line table rendering ────────────────────────────────────────────────

    @staticmethod
    def _render_kline_table(frame: KlineFrame, limit: int | None = None) -> str:
        """Render the K-line data as a text table (newest bar first)."""
        lines = [
            "序号 | 时间                | 开盘价    | 最高价    | 最低价    | 收盘价    | 阳阴 | 成交量    | EMA20     | ATR14",
            "-----+--------------------+----------+----------+----------+----------+------+----------+-----------+----------",
        ]
        bars = frame.bars[:limit] if limit is not None else frame.bars
        for i, bar in enumerate(bars):
            ema = frame.indicators.ema20[i]
            atr = frame.indicators.atr14[i]
            ema_str = f"{ema:.4f}" if not math.isnan(ema) else "N/A"
            atr_str = f"{atr:.4f}" if not math.isnan(atr) else "N/A"
            yang_yin = bar_candle_direction_label(bar)
            dt = format_epoch_for_display(bar.ts_open, short=True)
            lines.append(
                f"{bar.seq:<4} | {dt:<19} | {bar.open:<9.4f} | {bar.high:<9.4f} | "
                f"{bar.low:<9.4f} | {bar.close:<9.4f} | {yang_yin:<4} | {bar.volume:<9.0f} | "
                f"{ema_str:<10} | {atr_str}"
            )
        lines.append(_KLINE_INDICATOR_NOTE)
        return "\n".join(lines)

    @staticmethod
    def _render_kline_feature_table(frame: KlineFrame, limit: int | None = None) -> str:
        """Render方案 A single-bar geometry features for prompt grounding."""
        shown = limit if limit is not None else len(frame.bars)
        lines = [
            f"（几何特征：最近 {shown} 根已收盘 K 线；「类型」= 单字段 bar_type，优先级 inside/outside > doji/trend/flat/other；多棒形态已用完整窗口计算）",
            "序号 | 类型          | 实体比 | 上影比 | 下影比 | 收盘位置 | Range/ATR | EMA关系 | 与前棒重叠 | ii/iii | ioi | 微双 | 缺口 | EMA缺口数 | 近5突破 | 后续 | 量比20 | 量能",
            "-----+---------------+--------+--------+--------+----------+-----------+---------+------------+--------+-----+------+-------+-----------+---------+------+--------+------",
        ]
        for feat in compute_kline_geometry_features(frame, limit=limit):
            lines.append(
                f"{feat.seq:<4} | {feat.bar_type:<13} | "
                f"{_fmt_feature(feat.body_ratio):<6} | "
                f"{_fmt_feature(feat.upper_wick_ratio):<6} | "
                f"{_fmt_feature(feat.lower_wick_ratio):<6} | "
                f"{_fmt_feature(feat.close_position):<8} | "
                f"{_fmt_feature(feat.range_atr_ratio):<9} | "
                f"{feat.ema_relation:<7} | "
                f"{_fmt_feature(feat.overlap_prev_ratio):<10} | "
                f"{feat.inside_sequence:<6} | "
                f"{str(feat.ioi_pattern):<3} | "
                f"{feat.micro_double:<4} | "
                f"{feat.gap_bar:<5} | "
                f"{feat.ema_gap_count:<9} | "
                f"{feat.breakout_prev:<7} | "
                f"{feat.follow_through_1_2:<6} | "
                f"{_fmt_feature(feat.volume_ratio_20):<6} | "
                f"{feat.volume_state}"
            )
        lines.append(_KLINE_INDICATOR_NOTE)
        return "\n".join(lines)

    @staticmethod
    def _render_simple_market_features_block(frame: KlineFrame) -> str:
        """Render simple structure pre-computations (range, swings, HL count, MM).

        另追加两段独立的量化证据（移植自 6.16）：

        * **周期量化特征**（回撤深度/波段组数/通道线可画性）—— 框架把「回撤深度」
          定为主分类依据（市场诊断框架.txt:245）却无程序兜底，此块补上。
        * **尖峰量化特征**（连续趋势棒/实体重叠/衰竭信号）—— 尖峰判据与通道分类
          完全不同（看 K1-K8 而非 K40），且不依赖脆弱的枢轴识别。

        两者都是**证据而非判决**：extreme_tr 与 spike_stage 的综合裁定仍归模型。
        """
        try:
            features = compute_simple_market_features(frame)
            block = render_simple_market_features(features)
        except Exception as exc:  # noqa: BLE001
            logger.warning("_render_simple_market_features_block failed: %s", exc)
            block = ""

        extras: list[str] = []

        try:
            from pa_agent.ai.spike_detection import detect_spike

            det = detect_spike(frame)
            if det.grade != "none":
                extras.append(f"## 尖峰量化特征（程序预计算，仅作客观辅助）\n{det.note}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("spike block failed: %s", exc)

        try:
            from pa_agent.ai.cycle_features import (
                compute_cycle_features,
                render_cycle_features,
            )

            extras.append(render_cycle_features(compute_cycle_features(frame)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("cycle block failed: %s", exc)

        try:
            from pa_agent.ai.market_features import render_pattern_rules_block

            pattern_block = render_pattern_rules_block(frame)
            if pattern_block:
                extras.append(pattern_block)
        except Exception as exc:  # noqa: BLE001
            logger.warning("pattern rules block failed: %s", exc)

        try:
            from pa_agent.ai.feature_rules import evaluate_feature_rules, render_feature_rules

            feat_rules = evaluate_feature_rules(features)
            if feat_rules:
                extras.append(render_feature_rules(feat_rules))
        except Exception as exc:  # noqa: BLE001
            logger.warning("feature rules block failed: %s", exc)

        parts = [p for p in (block, *extras) if p]
        return "\n\n".join(parts)

    @staticmethod
    def _inject_market_features_block(prompt: str, frame: KlineFrame) -> str:
        """Refresh or insert program market-features into a Stage 1 user prompt."""
        block = PromptAssembler._render_simple_market_features_block(frame)
        if not block:
            return prompt
        return inject_market_features_section(prompt, block)

    # ── Stage 1 ───────────────────────────────────────────────────────────────

    def build_stage1(self, frame: KlineFrame, *, analysis_mode: str = "original") -> list[dict]:
        """Build the message list for Stage 1 (market diagnosis)."""
        system_content = self._build_stage1_system_prompt()
        user_content = self._build_stage1_user_prompt(frame, analysis_mode=analysis_mode)

        return [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ]

    def _stage1_window_bars(self) -> int:
        cfg = self._prompt_settings
        if cfg is None:
            return 40
        return int(getattr(cfg, "stage1_window_bars", 40) or 40)

    def build_stage1_delta(
        self,
        frame: KlineFrame,
        previous_record: AnalysisRecord,
        new_bar_count: int,
        *,
        analysis_mode: str = "original",
        provider_settings: Any | None = None,
        use_prefix_chain: bool | None = None,
        context_window: int = 128_000,
        context_warn_pct: float = 100.0,
        max_chain_messages: int = 0,
    ) -> list[dict]:
        """Stage 1 delta: full single-turn, or slim continuation on prior messages when budget allows.

        ``max_chain_messages`` > 0 forces a fresh conversation once the prior chain is that long,
        so the model's context (and its anchoring on earlier conclusions) does not grow all day.
        """
        from pa_agent.ai.deepseek_client import supports_kv_prefix_chain
        from pa_agent.ai.prompt_budget import stage1_delta_chain_within_budget

        full_user = self._build_stage1_delta_user_prompt(
            frame,
            previous_record,
            new_bar_count,
            analysis_mode=analysis_mode,
        )
        system_content = self._build_stage1_system_prompt()

        if use_prefix_chain is None:
            use_prefix_chain = supports_kv_prefix_chain(provider_settings)

        prev_msgs = list(getattr(previous_record, "stage1_messages", None) or [])
        shift_n = max(0, int(new_bar_count or 0))
        prev_resp = getattr(previous_record, "stage1_response", None) or {}
        prev_content = (
            prev_resp.get("content", "") if isinstance(prev_resp, dict) else ""
        )
        assistant_content = self._normalize_prev_stage1_assistant_for_incremental(
            previous_record,
            prev_content,
            shift_n=shift_n,
        )

        chain_ok = bool(use_prefix_chain and len(prev_msgs) >= 2 and assistant_content)
        if chain_ok and max_chain_messages > 0 and len(prev_msgs) >= max_chain_messages:
            logger.info(
                "Stage1 delta chain reset: prior chain has %s msgs (cap %s)",
                len(prev_msgs),
                max_chain_messages,
            )
            chain_ok = False
        slim_user = ""
        if chain_ok:
            slim_user = self._build_stage1_delta_continuation_user_prompt(
                frame,
                new_bar_count,
                shift_n=shift_n,
                analysis_mode=analysis_mode,
            )
            chain_ok = stage1_delta_chain_within_budget(
                prior_messages=prev_msgs,
                continuation_user_content=slim_user,
                context_window=context_window,
                warn_pct=context_warn_pct,
                updated_assistant_content=assistant_content,
            )

        if chain_ok:
            chain = [dict(m) for m in prev_msgs]
            if chain[0].get("role") != "system":
                chain.insert(0, {"role": "system", "content": system_content})
            elif chain[0].get("content") != system_content:
                chain[0] = {"role": "system", "content": system_content}
            if chain[-1].get("role") == "assistant":
                chain[-1] = {"role": "assistant", "content": assistant_content}
            else:
                chain.append({"role": "assistant", "content": assistant_content})
            chain.append({"role": "user", "content": slim_user})
            logger.info(
                "Stage1 delta 同对话续轮 msgs=%s slim_user_chars=%s (skip full framework/window)",
                len(chain),
                len(slim_user),
            )
            return chain

        logger.info(
            "Stage1 delta 新对话 msgs=2 full_user_chars=%s (无缓存链或接近上下文上限)",
            len(full_user),
        )
        return [
            {"role": "system", "content": system_content},
            {"role": "user", "content": full_user},
        ]

    def _build_stage1_delta_user_prompt(
        self,
        frame: KlineFrame,
        previous_record: AnalysisRecord,
        new_bar_count: int,
        *,
        analysis_mode: str = "original",
    ) -> str:
        from pa_agent.data.market_store import compact_stage1_for_delta

        pattern_block = self._stage1_pattern_supplement()
        prefill_hint = self._render_program_prefill_hint(frame)
        stage1_parts = [
            *self._stage1_framework_parts(),
            *([pattern_block] if pattern_block else []),
            _stage1_output_reminder_for_mode(analysis_mode),
        ]
        stage1_context = "\n\n---\n\n".join(p for p in stage1_parts if p)
        n_bars = len(frame.bars)
        window = min(self._stage1_window_bars(), n_bars)
        new_count = max(0, min(new_bar_count, n_bars))
        shift_n = new_count
        prev_diag = shift_kline_refs(
            previous_record.stage1_diagnosis or {}, shift_n
        )
        compact_prev = compact_stage1_for_delta(prev_diag if isinstance(prev_diag, dict) else {})

        new_kline_table = self._render_kline_table(frame, limit=new_count)
        new_feature_table = self._render_kline_feature_table(frame, limit=new_count)
        window_kline_table = self._render_kline_table(frame, limit=window)
        window_feature_table = self._render_kline_feature_table(frame, limit=window)
        simple_features_block = self._render_simple_market_features_block(frame)

        if n_bars > 40:
            bg_window = f"**长程背景 K{n_bars}–K41**（较老部分）：\n"
        else:
            bg_window = (
                f"**长程背景**（当前仅 {n_bars} 根，不足 41 根，与近期窗口重叠；"
                f"以程序预填 §2.2 为准）：\n"
            )

        return (
            "## 阶段一增量任务（单轮 · delta 模式）\n\n"
            "无对话记忆：下方「上轮程序态」替代 assistant 历史。用完整窗口表 + 新增 K 线独立重判；"
            "必须输出 **incremental_delta** 与完整阶段一 JSON。\n\n"
            "增量规则：\n"
            "- 新增 K 线可推翻上轮结论；未变字段可简短沿用但须用 K1 复核。\n"
            "- 支撑/阻力若被 K1 收盘击穿须重算。\n"
            "- gate_result=proceed 时 gate_trace 仍须 §1.2、§1.3、§2.1、§2.2、§2.5。\n\n"
            f"{_INCREMENTAL_OUTPUT_HARD_RULES}\n\n"
            f"{stage1_context}\n\n"
            "---\n\n"
            f"## 当前分析目标\n\n"
            f"品种:{frame.symbol} 周期:{frame.timeframe} K线数量:{n_bars} 新增已收盘K线:{new_count}\n"
            f"提示窗口：仅注入最近 {window} 根 OHLC/几何表（程序库保留全量 {n_bars} 根供审计）。\n\n"
            "## 上轮程序态（压缩 JSON，非聊天回放）\n\n"
            f"```json\n{json.dumps(compact_prev, ensure_ascii=False, indent=2)}\n```\n\n"
            f"## 新增 K线数据(共{new_count}根)\n\n{new_kline_table}\n\n"
            f"## 新增 K线几何特征(共{new_count}根)\n\n{new_feature_table}\n\n"
            f"## 近期窗口 K线数据(最近{window}根)\n\n{window_kline_table}\n\n"
            f"## 近期窗口 K线几何特征(最近{window}根)\n\n{window_feature_table}\n\n"
            f"## ⚠️ 分析窗口分层规则\n\n"
            f"{bg_window}"
            f"**近期结构 K{min(40, n_bars)}–K1** · **即时 K{min(8, n_bars)}–K1** · **信号 K{min(10, n_bars)}–K1**\n\n"
            + (f"{simple_features_block}\n\n" if simple_features_block else "")
            + (f"{prefill_hint}\n\n" if prefill_hint else "")
            + "请输出更新后的阶段一 JSON。\n\n"
            f"{_STAGE1_TAIL_REMINDER}"
        )

    def _build_stage1_delta_continuation_user_prompt(
        self,
        frame: KlineFrame,
        new_bar_count: int,
        *,
        shift_n: int,
        analysis_mode: str = "original",
    ) -> str:
        """Slim delta turn: new bars only; framework/window live in the first user above."""
        _ = analysis_mode
        prefill_hint = self._render_program_prefill_hint(frame)
        n_bars = len(frame.bars)
        new_count = max(0, min(new_bar_count, n_bars))
        new_kline_table = self._render_kline_table(frame, limit=new_count)
        new_feature_table = self._render_kline_feature_table(frame, limit=new_count)
        simple_features_block = self._render_simple_market_features_block(frame)

        return (
            "## 阶段一增量（delta · 同对话续轮）\n\n"
            "《市场诊断》规则与近期窗口 K 线表见**第一条 user**；上轮诊断见**上一条 assistant**。\n"
            f"本轮新增 {new_count} 根已收盘 K 线；序号整体 +{shift_n}（上轮 K1 → 本轮 K{shift_n + 1}）。\n"
            "须结合上方窗口与新增 K 独立复核，输出**完整**阶段一 JSON 与 **incremental_delta**；"
            "新增 K 可推翻上轮结论。\n\n"
            "增量规则：\n"
            "- 支撑/阻力若被 K1 收盘击穿须重算。\n"
            "- gate_result=proceed 时 gate_trace 仍须 §1.2、§1.3、§2.1、§2.2、§2.5。\n\n"
            f"{_INCREMENTAL_OUTPUT_HARD_RULES}\n\n"
            f"## 当前分析目标\n\n"
            f"品种:{frame.symbol} 周期:{frame.timeframe} K线数量:{n_bars} 新增已收盘K线:{new_count}\n\n"
            f"## 新增 K线数据(共{new_count}根)\n\n{new_kline_table}\n\n"
            f"## 新增 K线几何特征(共{new_count}根)\n\n{new_feature_table}\n\n"
            + (f"{simple_features_block}\n\n" if simple_features_block else "")
            + (f"{prefill_hint}\n\n" if prefill_hint else "")
            + "请输出更新后的阶段一 JSON。\n\n"
            f"{_STAGE1_TAIL_REMINDER}"
        )

    @staticmethod
    def _normalize_prev_stage1_assistant_for_incremental(
        previous_record: AnalysisRecord,
        raw_content: str,
        *,
        shift_n: int = 0,
    ) -> str:
        """Use validated diagnosis JSON in incremental context, not prose/markdown replies.

        When *shift_n* > 0, all K-line references in the previous diagnosis are
        mechanically shifted by +shift_n so that the numbers match this run's
        re-indexed K-line table (new bars occupy K1…K{shift_n}).
        """
        from pa_agent.ai.json_validator import format_model_json_for_context

        diag = getattr(previous_record, "stage1_diagnosis", None) or {}
        if isinstance(diag, dict) and diag:
            shifted = shift_kline_refs(diag, shift_n) if shift_n > 0 else diag
            return json.dumps(shifted, ensure_ascii=False, indent=2)

        formatted = format_model_json_for_context(raw_content)
        if formatted:
            return formatted

        logger.warning(
            "incremental stage1: could not normalize previous assistant to JSON; "
            "using raw stage1_response content (%d chars)",
            len(raw_content or ""),
        )
        return raw_content

    def build_incremental_stage1(
        self,
        frame: KlineFrame,
        previous_record: AnalysisRecord,
        new_bar_count: int,
        *,
        analysis_mode: str = "original",
        provider_settings: Any | None = None,
    ) -> list[dict]:
        """Build Stage 1 as a continuation-based incremental update.

        Structure:
          [0] system    - Stage 1 system prompt (same as full Stage 1)
          [1] user      - FULL Stage 1 user prompt rebuilt from the CURRENT frame
                          (complete re-indexed K-line table; K1 = newest closed bar)
          [2] assistant - Previous Stage 1 reply (K-refs shifted by +new_bar_count)
          [3] user      - Incremental task (new K-lines only, no full table)

        Why [1] is rebuilt every round instead of reusing the previous record's
        stored user message: the stored message freezes the K-line table at the
        FIRST full analysis, so from the second incremental round onward the
        model would see the initial snapshot plus only the newest bar, losing
        every bar closed in between. Rebuilding costs the prefix cache hit but
        guarantees the table the model reads always matches current reality and
        the re-indexed coordinate system the incremental prompt describes.
        """
        prev_s1_response = getattr(previous_record, "stage1_response", None) or {}

        # Extract previous Stage 1 assistant reply content
        prev_assistant_content = ""
        if isinstance(prev_s1_response, dict):
            prev_assistant_content = prev_s1_response.get("content", "") or ""

        prev_diag = getattr(previous_record, "stage1_diagnosis", None) or {}
        if not prev_assistant_content and not (
            isinstance(prev_diag, dict) and prev_diag
        ):
            raise ValueError(
                f"build_incremental_stage1: previous_record.stage1_response "
                f"has no 'content' field. "
                f"stage1_response type={type(prev_s1_response).__name__}, "
                f"keys={list(prev_s1_response.keys()) if isinstance(prev_s1_response, dict) else 'N/A'}. "
                f"record.meta: {getattr(previous_record, 'meta', '<missing>')!r}"
            )

        prev_assistant_content = self._normalize_prev_stage1_assistant_for_incremental(
            previous_record,
            prev_assistant_content,
            shift_n=int(new_bar_count or 0),
        )

        current_user_content = self._build_stage1_user_prompt(frame, analysis_mode=analysis_mode)

        prev_reasoning = ""
        if isinstance(prev_s1_response, dict):
            prev_reasoning = str(prev_s1_response.get("reasoning_content") or "")
        preserve_mimo = False
        if provider_settings is not None:
            from pa_agent.ai.mimo_compat import (
                build_assistant_api_message,
                is_mimo_provider,
            )

            preserve_mimo = is_mimo_provider(
                getattr(provider_settings, "base_url", ""),
                getattr(provider_settings, "model", ""),
            )
        if preserve_mimo:
            assistant_turn = build_assistant_api_message(
                prev_assistant_content,
                reasoning_content=prev_reasoning,
            )
        else:
            assistant_turn = {"role": "assistant", "content": prev_assistant_content}

        system_content = self._build_stage1_system_prompt()
        incremental_user_content = self._build_incremental_stage1_continuation_user_prompt(
            frame,
            previous_record,
            new_bar_count,
            analysis_mode=analysis_mode,
        )

        return [
            {"role": "system",    "content": system_content},
            {"role": "user",      "content": current_user_content},
            assistant_turn,
            {"role": "user",      "content": incremental_user_content},
        ]

    def _stage1_pattern_supplement(self) -> str:
        """Pattern tag table + briefs for Stage 1 (optional via settings)."""
        if self._prompt_settings is not None and not getattr(
            self._prompt_settings, "stage1_inject_pattern_briefs", True
        ):
            return ""
        return f"{STAGE1_DETECTED_PATTERNS_GUIDE}\n\n---\n\n{STAGE1_PATTERN_BRIEFS_BLOCK}"

    @staticmethod
    def _render_program_prefill_hint(frame: KlineFrame) -> str:
        """Render a compact block showing program pre-computed node verdicts.

        This is injected into the Stage 1 user prompt so the AI can see
        exactly what the deterministic engine computed for §1.1 / §2.3 / §2.4
        *before* making its own judgement.  The AI can still override via
        node_overrides when it sees structural evidence the program missed.

        Why this matters (from prompt_engineering 二元决策.txt §2.3/§2.4):
        - §2.3 direction is now a 5-signal vote; each signal value is exposed
          so the AI knows which signals contributed and why.
        - §2.4 Always In now has 3 gates (ratio, slope, swing+pullback); the
          AI can see whether Gate 3 confirmed or was weak.
        """
        try:
            from pa_agent.ai.decision_nodes import (
                judge_data_sufficiency,
                judge_direction,
                judge_always_in,
            )
            from pa_agent.ai.trend_context import (
                build_trend_context,
                render_three_window_summary,
            )

            hint_lines: list[str] = [
                "## 程序预填充节点判断依据（§1.1 / §2.3 / §2.4，供 AI 参考）",
                "",
                "程序已确定性计算以下节点，结果将写入 gate_trace。"
                "你可以在理解以下依据后，于 node_overrides 中提交有充分理由的覆盖。",
                "",
            ]

            # §1.1
            fill_11 = judge_data_sufficiency(frame)
            hint_lines.append(f"**§1.1 数据是否足够** → {fill_11.answer}")
            hint_lines.append(f"  依据：{fill_11.reason}")
            hint_lines.append("")

            # §2.3
            direction, fill_23 = judge_direction(frame)
            trend_ctx = build_trend_context(frame, direction)
            n_bars_hint = len(frame.bars)
            hint_lines.append(render_three_window_summary(frame, trend_ctx))
            hint_lines.append("")
            hint_lines.append(
                "**§2.2 长程背景 vs 近期方向（程序摘要，供 gate_trace 2.2 引用）**"
            )
            hint_lines.append(
                f"  背景方向（K{n_bars_hint}-K41）≈ {trend_ctx['background_direction']}；"
                f"交易主方向（近期）≈ {trend_ctx['trading_direction']}；"
                f"关系={trend_ctx['relationship']}"
                + ("；**冲突时不否决近期、不自动减半仓位**" if trend_ctx.get("conflict") else "")
            )
            hint_lines.append("")

            hint_lines.append(
                f"**§2.3 当前方向（多/空/中性）** → {fill_23.answer}"
                + (f"（branch={fill_23.branch}）" if fill_23.branch else "")
            )
            hint_lines.append(f"  依据：{fill_23.reason}")
            hint_lines.append("")

            # §2.4
            fill_24 = judge_always_in(frame)
            hint_lines.append(
                f"**§2.4 是否 Always In** → {fill_24.answer}"
                + (f"（branch={fill_24.branch}）" if fill_24.branch else "")
            )
            hint_lines.append(f"  依据：{fill_24.reason}")
            hint_lines.append("")

            hint_lines.append(
                "⚠️ §1.1 为锁定节点不可覆盖。§2.3/§2.4 可通过 node_overrides 覆盖，"
                "但门槛较高：\n"
                "  • §2.3 覆盖须指明具体 K 线序号+结构特征，且该特征超出五信号投票的计算范围；\n"
                "  • §2.4 近端K8-K1为主判、背景K20-K1仅参考；覆盖须基于近端结构突变证据；\n"
                "  • override_reason 必须具体，不接受「整体看跌」「感觉已变」等模糊描述。"
            )
            return "\n".join(hint_lines)
        except Exception as exc:  # noqa: BLE001
            logger.warning("_render_program_prefill_hint failed: %s", exc)
            return ""

    def _build_stage1_user_prompt(self, frame: KlineFrame, *, analysis_mode: str = "original") -> str:
        """Build the Stage 1 task turn; stage-specific rules stay out of system."""
        pattern_block = self._stage1_pattern_supplement()
        prefill_hint = self._render_program_prefill_hint(frame)
        stage1_parts = [
            *self._stage1_framework_parts(),
            *([pattern_block] if pattern_block else []),
            _stage1_output_reminder_for_mode(analysis_mode),
        ]
        stage1_context = "\n\n---\n\n".join(p for p in stage1_parts if p)
        kline_table = self._render_kline_table(frame)
        feature_table = self._render_kline_feature_table(frame)
        simple_features_block = self._render_simple_market_features_block(frame)
        n_bars = len(frame.bars)
        if n_bars > 40:
            bg_window = f"**长程背景 K{n_bars}–K41**（较老部分）：\n"
        else:
            bg_window = (
                f"**长程背景**（当前仅 {n_bars} 根，不足 41 根，与近期窗口重叠；"
                f"以程序预填 §2.2 为准）：\n"
            )
        return (
            "## 阶段一任务\n\n"
            "你现在只执行阶段一：市场诊断与闸门判断。不要评估具体下单、止损、止盈或仓位。\n\n"
            f"{stage1_context}\n\n"
            "---\n\n"
            f"## 当前分析目标\n\n"
            f"品种:{frame.symbol} 周期:{frame.timeframe} K线数量:{n_bars}\n"
            f"（K线序号：1=最新已收盘，最大 K{n_bars}；"
            f"每个决策节点的 bar_range 由你自行选择子区间，勿超出 K{n_bars}-K1）\n\n"
            f"## ⚠️ 分析窗口分层规则（与程序 §2.2/§2.3/§2.4 预填一致，必须遵守）\n\n"
            f"你收到全部 {n_bars} 根 K 线数据；下列分层与程序三窗口摘要**同一标准**：\n\n"
            f"{bg_window}"
            f"- swing 高低点、磁力位参考 → 写入 `htf_context`；§2.2 背景方向\n"
            f"- **禁止**用背景方向否决近期 `direction`；冲突时近期为主、背景作风险参考\n\n"
            f"**近期结构 K{min(40, n_bars)}–K1：**\n"
            f"- `cycle_position`、`direction`、通道/区间/波段主结构\n"
            f"- 程序 §2.3 方向投票与多数闸门 bar_range 优先此窗口\n\n"
            f"**即时惯性 K{min(8, n_bars)}–K1：**\n"
            f"- §2.4 Always In、§2.5 惯性强度、近端 spike_stage / 尖峰识别\n\n"
            f"**即时信号 K{min(10, n_bars)}–K1：**\n"
            f"- 信号棒/入场棒/二次入场/突破失败（阶段二 §9 裁定窗口）\n\n"
            f"**逐棒摘要 K5–K1：**\n"
            f"- `bar_by_bar_summary` **必须**恰好 5 条（窗口≥5 根时），每条 1 句 reason\n\n"
            f"## K线数据(序号1=最新已收盘K线,序号越大越早;不含当前未收盘K线;"
            f"阳阴列由程序按收盘价与开盘价计算:收盘>开盘=阳线,收盘<开盘=阴线,相等=平)\n\n"
            f"{kline_table}\n\n"
            "## K线几何特征(程序预计算；「类型」列为单字段 bar_type，判定优先级：inside/outside > doji/trend/flat/other；"
            "不替代周期判断；基于当前 N 根已收盘 K 线，指标非全历史延续)\n\n"
            f"{feature_table}\n\n"
            + (f"{simple_features_block}\n\n" if simple_features_block else "")
            + (f"{prefill_hint}\n\n" if prefill_hint else "")
            + f"请根据以上数据，严格输出阶段一 JSON 诊断结果。\n\n"
            f"{_STAGE1_TAIL_REMINDER}"
        )

    def _build_incremental_stage1_user_prompt(
        self,
        frame: KlineFrame,
        previous_record: AnalysisRecord,
        new_bar_count: int,
        *,
        analysis_mode: str = "original",
    ) -> str:
        """Build a Stage 1 update turn using the last completed analysis."""
        pattern_block = self._stage1_pattern_supplement()
        prefill_hint = self._render_program_prefill_hint(frame)
        stage1_parts = [
            *self._stage1_framework_parts(),
            *([pattern_block] if pattern_block else []),
            _stage1_output_reminder_for_mode(analysis_mode),
        ]
        stage1_context = "\n\n---\n\n".join(p for p in stage1_parts if p)
        n_bars = len(frame.bars)
        new_count = max(0, min(new_bar_count, n_bars))
        new_kline_table = self._render_kline_table(frame, limit=new_count)
        new_feature_table = self._render_kline_feature_table(frame, limit=new_count)
        full_kline_table = self._render_kline_table(frame)
        full_feature_table = self._render_kline_feature_table(frame)
        simple_features_block = self._render_simple_market_features_block(frame)
        prev_stage1_shifted = shift_kline_refs(
            previous_record.stage1_diagnosis or {}, new_count
        )
        prev_stage2_shifted = shift_kline_refs(
            previous_record.stage2_decision or {}, new_count
        )
        previous_summary = {
            "meta": {k: v for k, v in previous_record.meta.model_dump().items() if k != "ai_provider"},
            "stage1_diagnosis": prev_stage1_shifted,
            "stage2_decision": prev_stage2_shifted,
            "strategy_files_used": previous_record.strategy_files_used or [],
        }
        return (
            "## 阶段一增量任务\n\n"
            "你现在只执行阶段一：基于上一轮已完成分析和新增 K 线，更新市场诊断与闸门判断。\n"
            "不要评估具体下单、止损、止盈或仓位；这些留到阶段二。\n\n"
            "增量分析规则：\n"
            "- 先检查上一轮诊断在新增 K 线后是否仍成立。\n"
            "- 如果市场结构未被破坏，可以延续上一轮 cycle_position/direction，但必须用新增 K 线重新说明依据。\n"
            "- 如果新增 K 线出现突破、反转、极端波动或让原结论失效，必须更新诊断。\n"
            "- 必须输出顶层字段 **incremental_delta**（不可省略），结构示例：\n"
            '  "incremental_delta": {"new_closed_bars":["K1"],'
            '"changed_fields":["direction","cycle_position"],'
            '"summary":"相对上一轮：新增K1突破区间上沿，方向由中性转偏多"}\n'
            "- new_closed_bars 长度必须等于「新增已收盘K线」数量（1根则只写 [\"K1\"]）。\n"
            "- 并在 summary / risk_warning / gate_trace 中说明相对上一轮变化。\n"
            "- gate_result=proceed 时 gate_trace 仍须覆盖 §1.2、§1.3、§2.1、§2.2、§2.5（§1.1/§2.3/§2.4 由程序填充）。\n"
            "- 输出仍必须是完整阶段一 JSON，而不是差异补丁。\n\n"
            f"{_INCREMENTAL_OUTPUT_HARD_RULES}\n\n"
            f"{stage1_context}\n\n"
            "---\n\n"
            f"## 当前分析目标\n\n"
            f"品种:{frame.symbol} 周期:{frame.timeframe} K线数量:{n_bars} 新增已收盘K线:{new_count}\n"
            f"（K线序号：1=最新已收盘，最大 K{n_bars}；"
            f"每个决策节点的 bar_range 由你自行选择子区间，勿超出 K{n_bars}-K1）\n\n"
            f"⚠ 序号平移说明：本轮新增 {new_count} 根已收盘K线，上一轮所有 K 线序号整体 +{new_count}"
            f"（上一轮 K1 在本轮为 K{new_count + 1}）。下方「上一轮已完成分析」中所有 K 引用"
            f"（bar_range、reason、key_signals 等）均已由程序平移成本轮坐标，可直接引用，无需再换算。\n\n"
            "## 上一轮已完成分析（仅作为延续上下文）\n\n"
            f"```json\n{json.dumps(previous_summary, ensure_ascii=False, indent=2)}\n```\n\n"
            f"## 新增 K线数据(共{new_count}根，序号1=最新已收盘；含阳阴列)\n\n"
            f"{new_kline_table}\n\n"
            f"## 新增 K线几何特征(共{new_count}根；多棒形态按完整{n_bars}根窗口计算，"
            f"与前棒重叠/内包/ioi 以完整表为准)\n\n"
            f"{new_feature_table}\n\n"
            f"## 当前完整 K线数据(共{n_bars}根，用于必要时复核整体结构；含阳阴列)\n\n"
            f"{full_kline_table}\n\n"
            f"## 当前完整 K线几何特征(用于逐棒辅助，不替代周期判断；"
            f"基于当前 N 根已收盘 K 线，指标非全历史延续)\n\n"
            f"{full_feature_table}\n\n"
            + (f"{simple_features_block}\n\n" if simple_features_block else "")
            + (f"{prefill_hint}\n\n" if prefill_hint else "")
            + "请基于上一轮结论、新增K线和当前完整K线，严格输出更新后的阶段一 JSON 诊断结果。\n\n"
            f"{_STAGE1_TAIL_REMINDER}"
        )

    def _build_incremental_stage1_continuation_user_prompt(
        self,
        frame: KlineFrame,
        previous_record: AnalysisRecord,
        new_bar_count: int,
        *,
        analysis_mode: str = "original",
    ) -> str:
        """Build the incremental continuation user turn (message [3] in 4-message mode).

        Only sends NEW K-line data; the model can reference the full K-line table
        from the previous Stage 1 user message ([1]) above.
        Injects program prefill hint so the AI knows updated §2.3/§2.4 verdicts
        even when the full K-line table is not re-sent.
        """
        prefill_hint = self._render_program_prefill_hint(frame)
        simple_features_block = self._render_simple_market_features_block(frame)
        if simple_features_block:
            simple_features_block = _MARKET_FEATURES_AUTHORITY_NOTE + simple_features_block
        n_bars = len(frame.bars)
        new_count = max(0, min(new_bar_count, n_bars))
        new_kline_table = self._render_kline_table(frame, limit=new_count)
        new_feature_table = self._render_kline_feature_table(frame, limit=new_count)
        shift_n = max(0, min(new_bar_count, n_bars))
        prev_stage1_shifted = shift_kline_refs(
            previous_record.stage1_diagnosis or {}, shift_n
        )
        prev_stage2_shifted = shift_kline_refs(
            previous_record.stage2_decision or {}, shift_n
        )
        previous_summary = {
            "meta": {k: v for k, v in previous_record.meta.model_dump().items() if k != "ai_provider"},
            "stage1_diagnosis": prev_stage1_shifted,
            "stage2_decision": prev_stage2_shifted,
            "strategy_files_used": previous_record.strategy_files_used or [],
        }
        return (
            "## 阶段一增量更新任务\n\n"
            "上方是你上一轮完成的阶段一诊断。现在基于新增 K 线，更新诊断与闸门判断。\n"
            "完整 K 线数据已包含在上方阶段一用户消息中（K线序号已重新编号，"
            "K1=当前最新已收盘K线），你可以回溯查看任何历史 K 线。\n"
            "⚠ 序号平移说明：本轮新增了 " + str(shift_n) + " 根已收盘K线，"
            "上一轮所有 K 线序号整体 +" + str(shift_n) + "（上一轮 K1 在本轮为 K" + str(shift_n + 1) + "）。"
            "你上方看到的「上一轮阶段一诊断」中所有 K 引用（bar_range、reason、key_signals 等）"
            "均已由程序平移成本轮坐标，可直接引用，无需再换算。\n\n"
            "⚠ 反锚定要求——这是增量分析最重要的原则：\n"
            "- 不要因为上一轮已得出结论就倾向于延续它；上一轮结论只是参考起点，不是约束。\n"
            "- 如果新增 K 线改变了市场结构（突破、反转、趋势加速/衰竭），必须果断推翻上一轮结论，而非在旧结论上微调。\n"
            "- 判断标准：如果你是第一次看到这组完整 K 线（包括上方历史K线+新增K线），你会得出什么结论？那才是正确结论。\n"
            "- 每次增量更新都应视为一次重新诊断——只是你不必重复描述未变的部分。\n\n"
            "增量分析规则：\n"
            "- 先独立审视完整 K 线数据，形成自己的判断，再与上一轮结论对照。\n"
            "- 如果市场结构确实未被破坏，可以延续上一轮 cycle_position/direction，但必须用新增 K 线重新说明依据。\n"
            "- 如果新增 K 线出现突破、反转、极端波动或让原结论失效，必须更新诊断——宁可过度更新，不可锚定延续。\n"
            "- 若 K1 收盘已突破上一轮 resistance_levels 或跌破 support_levels，必须重算支撑/阻力，"
            "不得原样延续已失效价位（程序也会按收盘价剔除失效档位）。\n"
            "- 必须输出顶层字段 **incremental_delta**（不可省略），结构示例：\n"
            '  "incremental_delta": {"new_closed_bars":["K1"],'
            '"changed_fields":["direction","cycle_position"],'
            '"summary":"相对上一轮：新增K1突破区间上沿，方向由中性转偏多"}\n'
            "- new_closed_bars 长度必须等于「新增已收盘K线」数量（1根则只写 [\"K1\"]）。\n"
            "- 并在 summary / risk_warning / gate_trace 中说明相对上一轮变化。\n"
            "- gate_result=proceed 时 gate_trace 仍须覆盖 §1.2、§1.3、§2.1、§2.2、§2.5（§1.1/§2.3/§2.4 由程序填充）。\n"
            "- 输出仍必须是完整阶段一 JSON，而不是差异补丁。\n\n"
            f"{_INCREMENTAL_OUTPUT_HARD_RULES}\n\n"
            f"## 当前分析目标更新\n\n"
            f"品种:{frame.symbol} 周期:{frame.timeframe} K线数量:{n_bars} 新增已收盘K线:{new_count}\n"
            f"（K线序号已重新编号：1=最新已收盘，最大 K{n_bars}；"
            f"每个决策节点的 bar_range 由你自行选择子区间，勿超出 K{n_bars}-K1）\n\n"
            "## 上一轮已完成分析（仅作为延续上下文）\n\n"
            f"```json\n{json.dumps(previous_summary, ensure_ascii=False, indent=2)}\n```\n\n"
            f"## 新增 K线数据(共{new_count}根，序号1=最新已收盘；含阳阴列)\n\n"
            f"{new_kline_table}\n\n"
            f"## 新增 K线几何特征(共{new_count}根；多棒形态按完整{n_bars}根窗口计算，"
            f"与前棒重叠/内包/ioi 以完整表为准)\n\n"
            f"{new_feature_table}\n\n"
            + (f"{simple_features_block}\n\n" if simple_features_block else "")
            + (f"{prefill_hint}\n\n" if prefill_hint else "")
            + "请基于上方完整K线数据、上一轮结论和新增K线，严格输出更新后的阶段一 JSON 诊断结果。\n\n"
            f"{_STAGE1_TAIL_REMINDER}"
        )

    # ── Stage 2 ───────────────────────────────────────────────────────────────

    def build_stage2(
        self,
        frame: KlineFrame,
        stage1_json: dict,
        strategy_files: list[str],
        experience_entries: list[Any],
        *,
        decision_stance: str = "conservative",
    ) -> list[dict]:
        """Build a standalone Stage 2 request (kept for tests/tools)."""
        system_content = self._build_stage2_system_prompt()
        user_content = self._build_stage2_user_prompt(
            frame=frame,
            stage1_json=stage1_json,
            strategy_files=strategy_files,
            experience_entries=experience_entries,
            decision_stance=decision_stance,
            enable_next_bar_prediction=False,
            enable_next_cycle_prediction=False,
        )
        return [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ]

    @staticmethod
    def _render_previous_prediction(previous_record: Any) -> str:
        """Render previous-bar prediction summary for incremental context (R5.2)."""
        if previous_record is None:
            return ""
        # previous_record may be AnalysisRecord or dict-like
        s2 = getattr(previous_record, "stage2_decision", None)
        if s2 is None and isinstance(previous_record, dict):
            s2 = previous_record.get("stage2_decision")
        if not isinstance(s2, dict):
            return ""
        pred = s2.get("next_bar_prediction")
        if not isinstance(pred, dict):
            return ""

        unpredictable = bool(pred.get("unpredictable", False))
        if unpredictable:
            return (
                "## 上一轮下一根K线预测\n\n"
                "上一轮标记为不可预测；本轮请独立判断。\n"
            )

        direction = pred.get("direction") or "—"
        probs = pred.get("probabilities") or {}
        bull = probs.get("bullish", "?")
        bear = probs.get("bearish", "?")
        neut = probs.get("neutral", "?")
        dir_zh = {"bullish": "阳线", "bearish": "阴线", "neutral": "中性"}.get(direction, direction)
        return (
            "## 上一轮下一根K线预测\n\n"
            f"方向：{dir_zh}（阳 {bull}% / 阴 {bear}% / 中性 {neut}%）。"
            "本轮请基于最新数据独立重新预测，不必延续上轮结论。\n"
        )

    @staticmethod
    def _normalize_stage1_assistant_for_chain(
        stage1_json: dict,
        stage1_reply_content: str,
    ) -> str:
        """Compact validated Stage 1 JSON for assistant turn in prefix-chain mode."""
        from pa_agent.ai.json_validator import format_model_json_for_context

        if isinstance(stage1_json, dict) and stage1_json:
            return json.dumps(stage1_json, ensure_ascii=False, indent=2)
        formatted = format_model_json_for_context(stage1_reply_content)
        if formatted:
            return formatted
        return stage1_reply_content or ""

    def build_stage2_continuation(
        self,
        *,
        frame: KlineFrame,
        stage1_messages: list[dict],
        stage1_reply_content: str,
        stage1_json: dict,
        strategy_files: list[str],
        experience_entries: list[Any],
        decision_stance: str = "conservative",
        previous_record: Any | None = None,
        enable_next_bar_prediction: bool = False,
        enable_next_cycle_prediction: bool = False,
        provider_settings: Any | None = None,
        use_prefix_chain: bool | None = None,
        structure_flip_cooldown_bars: int = 3,
        mt5_execution_settings: Any | None = None,
        htf_frame: KlineFrame | None = None,
        program_market_state: dict | None = None,
    ) -> list[dict]:
        """Build Stage 2 messages, optionally chaining after Stage 1 for KV cache.

        Prefix-chain mode (DeepSeek native, default when safe):
          [system, user(S1…), assistant(S1 JSON), user(S2 task only)]

        Standalone mode (OpenClaw Agent and similar):
          [system, user(S2 task + full K-line tables)]
        """
        from pa_agent.ai.deepseek_client import supports_kv_prefix_chain

        if use_prefix_chain is None:
            use_prefix_chain = supports_kv_prefix_chain(provider_settings)

        chain_after_s1 = bool(use_prefix_chain and stage1_messages)
        stage2_user_content = self._build_stage2_user_prompt(
            frame=frame,
            stage1_json=stage1_json,
            strategy_files=strategy_files,
            experience_entries=experience_entries,
            decision_stance=decision_stance,
            previous_record=previous_record,
            enable_next_bar_prediction=enable_next_bar_prediction,
            enable_next_cycle_prediction=enable_next_cycle_prediction,
            omit_kline_block=chain_after_s1,
            structure_flip_cooldown_bars=structure_flip_cooldown_bars,
            mt5_execution_settings=mt5_execution_settings,
            htf_frame=htf_frame,
            program_market_state=program_market_state,
        )

        if chain_after_s1:
            assistant_content = self._normalize_stage1_assistant_for_chain(
                stage1_json,
                stage1_reply_content,
            )
            chain = [dict(m) for m in stage1_messages]
            # stage1_messages already ends with the assistant turn (validate_with_retry
            # appends it via append_assistant_turn). Appending another assistant
            # message would produce two consecutive assistant turns, which breaks
            # the chat alternation contract and some providers reject outright.
            # Replace the trailing assistant content with the normalised JSON
            # instead of duplicating it.
            if chain and chain[-1].get("role") == "assistant":
                chain[-1] = {"role": "assistant", "content": assistant_content}
            else:
                chain.append({"role": "assistant", "content": assistant_content})
            chain.append({"role": "user", "content": stage2_user_content})
            return chain

        system_content = self._build_stage2_system_prompt()
        return [
            {"role": "system", "content": system_content},
            {"role": "user", "content": stage2_user_content},
        ]

    def _build_stage2_user_prompt(
        self,
        *,
        frame: KlineFrame,
        stage1_json: dict,
        strategy_files: list[str],
        experience_entries: list[Any],
        decision_stance: str = "conservative",
        previous_record: Any | None = None,
        enable_next_bar_prediction: bool = False,
        enable_next_cycle_prediction: bool = False,
        omit_kline_block: bool = False,
        structure_flip_cooldown_bars: int = 3,
        mt5_execution_settings: Any | None = None,
        htf_frame: KlineFrame | None = None,
        program_market_state: dict | None = None,
    ) -> str:
        """Build the Stage 2 task turn for standalone or prefix-chain mode."""
        from pa_agent.ai.decision_continuity import (
            build_continuity_context,
            render_continuity_prompt_block,
        )
        from pa_agent.mt5_bridge.prompt_snapshot import (
            render_mt5_broker_state_prompt_block,
            snapshot_pa_broker_state,
        )

        stance_block = build_decision_stance_guidance(normalize_stance(decision_stance))
        mt5_block = render_mt5_broker_state_prompt_block(
            snapshot_pa_broker_state(mt5_execution_settings)
        )
        continuity_ctx = build_continuity_context(
            frame=frame,
            stage1_json=stage1_json,
            previous_record=previous_record,
            cooldown_bars=structure_flip_cooldown_bars,
        )
        continuity_block = render_continuity_prompt_block(continuity_ctx)
        conflict_block = self._render_trend_conflict_guidance(
            stage1_json,
            program_market_state=program_market_state,
        )
        transition_block = self._render_transition_guidance(
            stage1_json,
            program_market_state=program_market_state,
        )
        planned_limit_block = self._render_planned_limit_hint(
            stage1_json,
            frame,
            htf_frame,
            market_state=program_market_state,
            dedupe_caps=self._dedupe_caps_with_market_state()
            and bool(program_market_state),
        )
        market_state_block = ""
        if program_market_state:
            from pa_agent.ai.market_state import render_market_state_v1_prompt_block

            market_state_block = render_market_state_v1_prompt_block(
                program_market_state,
                compact_json=self._market_state_compact_json(),
            )
        htf_filter_block = ""
        if htf_frame is not None and not program_market_state:
            from pa_agent.ai.cap_9_0p import render_htf_filter_prompt_block

            htf_filter_block = render_htf_filter_prompt_block(htf_frame)
        if self._use_formula_card():
            from pa_agent.ai.pa_indicators import (
                compute_pa_formula_snapshot,
                render_pa_formula_card,
            )

            strategy_blocks = [
                render_pa_formula_card(compute_pa_formula_snapshot(frame))
            ]
        else:
            strategy_blocks = [
                self._load(name)
                for name in stage2_user_task_txt_files(
                    strategy_files,
                    direction=str(stage1_json.get("direction", "") or ""),
                    load_full_strategy_library=self._load_full_strategy_library(),
                )
            ]
        stage2_parts = [
            stance_block,
            mt5_block,
            continuity_block,
            conflict_block,
            transition_block,
            market_state_block,
            htf_filter_block,
            planned_limit_block,
            *strategy_blocks,
        ]
        if experience_entries:
            max_chars = 400
            if self._prompt_settings is not None:
                max_chars = int(
                    getattr(
                        self._prompt_settings,
                        "experience_max_chars_per_entry",
                        400,
                    )
                )
            stage2_parts.append(
                self._render_experience(
                    experience_entries,
                    max_chars_per_entry=max_chars,
                )
            )
        stage2_parts.append(
            render_stage2_output_contract(self._risk_settings)
        )
        stage2_parts.extend(
            _build_stage2_prediction_blocks(
                enable_next_bar=enable_next_bar_prediction,
                enable_next_cycle=enable_next_cycle_prediction,
            )
        )
        # Static strategy / contract blocks first → better KV prefix reuse across runs.
        stage2_context = "\n\n---\n\n".join(p for p in stage2_parts if p)

        from pa_agent.util.price_tick import format_breakout_tick_hint

        n_bars = len(frame.bars)
        breakout_tick_hint = format_breakout_tick_hint(frame)
        prev_pred_block = (
            self._render_previous_prediction(previous_record)
            if enable_next_bar_prediction
            else ""
        )
        compact_s1 = json.dumps(
            self._compact_stage1_for_stage2(stage1_json),
            ensure_ascii=False,
            indent=2,
        )

        if omit_kline_block:
            kline_block = (
                "## K线数据\n\n"
                "K 线表与几何特征见**上方阶段一用户消息**（K1=最新已收盘）。"
                "阶段一诊断 JSON 见**上一条 assistant**，本消息不再重复粘贴。\n\n"
            )
            if breakout_tick_hint:
                kline_block += f"{breakout_tick_hint}\n\n"
        else:
            kline_table = self._render_kline_table(frame)
            feature_table = self._render_kline_feature_table(frame)
            simple_features_block = self._render_simple_market_features_block(frame)
            kline_block = (
                f"## K线数据(共{n_bars}根，含阳阴列；各节点 bar_range 由你据实填写)\n\n"
                f"{kline_table}\n\n"
                "## K线几何特征(程序预计算，仅作逐棒客观辅助；不得替代交易者方程；"
                "基于当前 N 根已收盘 K 线，指标非全历史延续)\n\n"
                f"{feature_table}\n\n"
            )
            if simple_features_block:
                kline_block += f"{simple_features_block}\n\n"
            if breakout_tick_hint:
                kline_block += f"{breakout_tick_hint}\n\n"

        if omit_kline_block:
            kline_intro = (
                "阶段一 K 线与诊断分别见上方 user 与上一条 assistant，请直接引用。\n\n"
            )
            s1_block = ""
            decision_ref = (
                "请按 system 中《二元决策》§3–§11、§14 输出 JSON 决策结果"
            )
        else:
            kline_intro = "本消息下方附有完整 K 线表与几何特征。\n\n"
            s1_block = (
                f"## 阶段一诊断结果\n\n```json\n{compact_s1}\n```\n\n"
            )
            decision_ref = (
                "请根据以上诊断和K线数据,按《二元决策.txt》§3–§11、§14 输出 JSON 决策结果"
            )
        return (
            f"{_STAGE2_API_TASK_RULE}\n\n"
            "## 阶段二任务\n\n"
            "你现在独立执行阶段二：交易决策、风险收益和下单方式评估（基于阶段一诊断结果）。\n"
            + (
                f"{kline_intro}"
                if omit_kline_block
                else (
                    "以下 JSON 是程序校验通过后的阶段一诊断结果，请以此为权威依据；"
                    f"{kline_intro}"
                )
            )
            + f"{stage2_context}\n\n"
            "---\n\n"
            f"{s1_block}"
            f"{kline_block}"
            f"{prev_pred_block + chr(10) if prev_pred_block else ''}"
            f"{decision_ref}"
            f"(含 decision_trace 与 terminal)。\n"
            f"注意:如果判断不下单,entry_price、take_profit_price、take_profit_price_2、stop_loss_price、order_direction 必须全部为 null。\n\n"
            f"{_stage2_tail_reminder(enable_next_cycle=enable_next_cycle_prediction)}"
        )

    def stage2_system_prompt_only(
        self,
        strategy_files: list[str],
        experience_entries: list[Any],
    ) -> str:
        """Return the shared system prompt used by Stage 2 requests."""
        return self._build_stage2_system_prompt()

    @staticmethod
    def _compact_stage1_for_stage2(stage1_json: dict) -> dict:
        """Subset of Stage 1 fields needed for Stage 2 (reduces prompt noise)."""
        keys = (
            "cycle_position",
            "alternative_cycle_position",
            "direction",
            "diagnosis_confidence",
            "spike_stage",
            "market_phase",
            "transition_risk",
            "detected_patterns",
            "key_signals",
            "htf_context",
            "trend_context",
            "entry_setup",
            "support_levels",
            "resistance_levels",
            "strategy_files_needed",
            "risk_warning",
            "bar_analysis",
            "bar_by_bar_summary",
            "gate_trace",
            "gate_result",
        )
        return {k: stage1_json[k] for k in keys if k in stage1_json}

    @staticmethod
    def _render_trend_conflict_guidance(
        stage1_json: dict,
        *,
        program_market_state: dict | None = None,
    ) -> str:
        """Stage-2 guidance when long-range background conflicts with recent direction."""
        tc = stage1_json.get("trend_context")
        if not isinstance(tc, dict) or not tc.get("conflict"):
            return ""
        if isinstance(program_market_state, dict) and program_market_state.get(
            "short_cap_reason"
        ):
            return ""
        bg = tc.get("background_direction", "neutral")
        td = tc.get("trading_direction", "neutral")
        spike = tc.get("recent_spike")
        lines = [
            "## 新旧趋势冲突指导（Brooks 并列原则）",
            "",
            f"长程背景方向：**{bg}**；交易主方向（近期）：**{td}**。",
            f"- {tc.get('with_trend_rule', '')}",
            "- **禁止**产出逆近期主方向的三价；顺近期即顺势。",
            "- 禁止追高潮/SCS；climax_risk 预警或触发后禁追原方向。",
            "- 在 risk_assessment / watch_points 写明长程背景磁力位。",
        ]
        if spike:
            lines.append(f"- 程序检测到近端 **{spike}** 尖峰：优先按尖峰/回撤逻辑，不追突破。")
        if spike == "bullish" or str(td).lower() == "bullish":
            lines.append(
                "- 近端 **上涨尖峰/多头主方向**：**暂停** AIS 反弹做空与阻力限价（§9.0P 逆势侧盖帽）。"
            )
        return "\n".join(lines) + "\n"

    @staticmethod
    def _render_transition_guidance(
        stage1_json: dict,
        *,
        program_market_state: dict | None = None,
    ) -> str:
        """Render dynamic risk guidance from Stage 1 market_phase fields."""
        if stage1_json.get("market_phase") != "transitioning":
            return ""
        if isinstance(program_market_state, dict):
            sides = program_market_state.get("allowed_order_sides") or []
            if sides == ["wait"] or (
                program_market_state.get("short_cap_reason")
                and program_market_state.get("long_cap_reason")
            ):
                return ""
        risk = stage1_json.get("transition_risk") or "medium"
        if risk == "high":
            size = "trade_confidence 倾向 30–45，只接受二次入场/突破回踩/边界强信号"
            selectivity = "只接受最清晰的二次入场、突破回踩或边界信号"
        elif risk == "medium":
            size = "trade_confidence 倾向 45–60，放弃弱信号与中部位置"
            selectivity = "选择性入场，放弃弱信号和中间位置"
        else:
            size = "trade_confidence 略降（约 55–65）"
            selectivity = "保持正常流程，但在 reason 中说明状态转换风险"
        return (
            "## 状态转换期风险指导\n\n"
            f"阶段一判断 market_phase=transitioning，transition_risk={risk}。\n"
            f"- 信号把握：{size}（**禁止**在 JSON 写仓位比例/手数）。\n"
            f"- 入场选择：{selectivity}。\n"
            "- 不因为状态转换而跳过 §9、§10、§14；只是提高信号质量门槛并降低交易频率。"
        )

    @staticmethod
    def _parse_level_midpoint(raw: object) -> float | None:
        """Parse support/resistance level string to a numeric midpoint."""
        if raw is None:
            return None
        text = str(raw).strip()
        if not text:
            return None
        if "-" in text:
            parts = [p.strip() for p in text.split("-", 1)]
            try:
                lo = float(parts[0])
                hi = float(parts[1])
                return (lo + hi) / 2.0
            except (TypeError, ValueError, IndexError):
                return None
        try:
            return float(text)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _render_planned_limit_hint(
        stage1_json: dict,
        frame: KlineFrame,
        htf_frame: KlineFrame | None = None,
        *,
        market_state: dict | None = None,
        dedupe_caps: bool = False,
    ) -> str:
        """Contextual hint when channel/range structure favors planned limit orders."""
        cycle = str(stage1_json.get("cycle_position", "") or "").strip().lower()
        from pa_agent.ai.cap_9_0p import (
            combined_short_cap_reason,
            render_9_0p_short_cap_block,
        )

        if market_state and market_state.get("short_cap_reason"):
            short_cap = str(market_state["short_cap_reason"])
        else:
            short_cap = combined_short_cap_reason(stage1_json, frame, htf_frame)
        allowed_cycles = (
            "broad_channel",
            "trading_range",
            "normal_channel",
            "trending_tr",
        )
        if cycle not in allowed_cycles:
            if market_state and dedupe_caps:
                return ""
            if short_cap:
                return render_9_0p_short_cap_block(short_cap)
            return ""

        bars = getattr(frame, "bars", None) or ()
        if not bars:
            return ""

        try:
            close = float(getattr(bars[0], "close", 0))
        except (TypeError, ValueError):
            return ""

        indicators = getattr(frame, "indicators", None)
        atr = None
        try:
            atr_vals = getattr(indicators, "atr14", ()) or ()
            if atr_vals and not math.isnan(float(atr_vals[0])):
                atr = float(atr_vals[0])
        except (TypeError, ValueError, IndexError):
            atr = None

        proximity = max(atr * 0.35, abs(close) * 0.0008) if atr and atr > 0 else abs(close) * 0.002

        supports = stage1_json.get("support_levels") or []
        resistances = stage1_json.get("resistance_levels") or []
        if not isinstance(supports, list):
            supports = []
        if not isinstance(resistances, list):
            resistances = []

        near_support: float | None = None
        near_resist: float | None = None
        support_label = ""
        resist_label = ""
        for lv in supports:
            mid = PromptAssembler._parse_level_midpoint(lv)
            if mid is not None and mid <= close and abs(close - mid) <= proximity:
                if near_support is None or mid > near_support:
                    near_support = mid
                    support_label = str(lv)
        for lv in resistances:
            mid = PromptAssembler._parse_level_midpoint(lv)
            if mid is not None and mid >= close and abs(close - mid) <= proximity:
                if near_resist is None or mid < near_resist:
                    near_resist = mid
                    resist_label = str(lv)

        direction = str(stage1_json.get("direction", "neutral") or "neutral").strip().lower()
        if dedupe_caps and market_state:
            lines = [
                "## §9.0P 限价提示（盖帽见 MarketStateV1）",
                f"- cycle=**{cycle}**；无信号棒则 §9.0P → 三价写入 decision。",
                "- 定价：entry→TP1→TP2→stop。",
            ]
        else:
            lines = [
                "## §9.0 / §9.0P 计划型限价提示（程序根据阶段一结构生成）",
                "",
                "**优先级：市场周期 + 方向背景 > 独立信号棒。**",
                f"- cycle_position=**{cycle}** → 默认优先考虑 **限价单**（§11），"
                "尤其在通道/区间 **边界** 或 **顺势回撤/反弹结构位**（非中部）。",
                "- 若无强信号棒：§9.0=否，**必须** 继续写 **§9.0P** 并尝试背景限价三价。",
                "- §9.0P=是：signal_bar.bar=null、quality=invalid；entry_bar pending；"
                "三价写入 decision，不要只在 watch_points 写触发条件。",
                "- 定价：先定结构 TP1/TP2，再定结构 stop；RR>1.0 时程序自动向外扩 stop（保持 TP 不变）。",
            ]
            if short_cap:
                lines.extend(
                    [
                        "",
                        "### §9.0P 逆势侧盖帽（本轮回生效）",
                        f"- **禁止做空侧**计划型限价（含 AIS 反弹至阻力）：{short_cap}",
                        "- 仅 wait 或顺尖峰方向；细则见「二元决策」§9.0P 逆势侧盖帽。",
                    ]
                )
        if near_support is not None:
            lines.append(
                f"- 价格靠近下方支撑 **{support_label}**（约 {near_support:.4f}）→ "
                "可评估 **做多限价单**（回撤至支撑买入）。"
            )
        if near_resist is not None:
            if short_cap:
                lines.append(
                    f"- 价格靠近上方阻力 **{resist_label}**（约 {near_resist:.4f}）→ "
                    "盖帽生效，**不**评估做空限价单。"
                )
            else:
                lines.append(
                    f"- 价格靠近上方阻力 **{resist_label}**（约 {near_resist:.4f}）→ "
                    "可评估 **做空限价单**（反弹至阻力卖出）。"
                )
        if near_support is None and near_resist is None:
            lines.append(
                "- 未识别到极近的支撑/阻力；若仍在通道/区间边界区域，"
                "请结合 K 线摆动高低点与 EMA 自行定价。"
            )
        if direction == "neutral":
            lines.append(
                "- 阶段一 direction=neutral：**§9.0P 默认 wait**（禁止双边边界挂单）。"
            )
        return "\n".join(lines) + "\n"

    @staticmethod
    def _render_experience(
        entries: list[Any],
        *,
        max_chars_per_entry: int = 400,
    ) -> str:
        """Render experience library entries as a text block."""
        lines = [
            "## 经验库(最近案例,供参考)",
            "以下案例仅作对照，**不得**因相似就改变对本图结构/方向的独立判断。",
        ]
        for i, entry in enumerate(entries, 1):
            if isinstance(entry, dict):
                blob = json.dumps(entry, ensure_ascii=False, indent=2)
            elif hasattr(entry, "content"):
                blob = json.dumps(
                    getattr(entry, "content", entry),
                    ensure_ascii=False,
                    indent=2,
                )
            else:
                blob = str(entry)
            if len(blob) > max_chars_per_entry:
                blob = blob[: max_chars_per_entry - 3] + "..."
            lines.append(f"\n### 案例 {i}\n```json\n{blob}\n```")
        return "\n".join(lines)
