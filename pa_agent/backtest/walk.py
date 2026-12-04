"""Sparse model walk. Not chained: each step sees only the bars up to that close.

One position: after a fill, later steps are skipped until the trade exits.
"""
from __future__ import annotations

import logging
import tempfile
from datetime import datetime
from pathlib import Path

from pa_agent.backtest.replay import _median_range, _tf_ms
from pa_agent.util.trade_metrics import atr14_at_index, min_stop_risk_required
from pa_agent.backtest.simulator import TradeOutcome, simulate_trade_on_bars
from pa_agent.backtest.history import forward_bars_after_ms, forward_closed_bars, scale_fill_bars
from pa_agent.config.paths import EXPERIENCE_DIR, PROMPT_DIR, SETTINGS_JSON_PATH
from pa_agent.config.settings import Settings, load_settings
from pa_agent.data.base import KlineBar
from pa_agent.data.snapshot import build_analysis_frame

logger = logging.getLogger(__name__)

_ORDER_TYPES = {"限价单", "突破单", "市价单"}


def _decision(record) -> dict:
    raw = getattr(record, "stage2_decision", None) or {}
    if not isinstance(raw, dict):
        return {}
    inner = raw.get("decision")
    if isinstance(inner, dict):
        return inner
    if raw.get("order_type"):
        return raw
    return {}


def _iso(ms: int | None) -> str:
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M")


def _merge_usage_total(acc: dict, part: dict | None) -> None:
    if not part:
        return
    for key in ("prompt_tokens", "cached_prompt_tokens", "completion_tokens", "total_tokens"):
        acc[key] = int(acc.get(key, 0) or 0) + int(part.get(key, 0) or 0)
    acc["llm_steps"] = int(acc.get("llm_steps", 0) or 0) + 1


def walk_indices(
    bars_asc: list[KlineBar],
    indices: list[int],
    *,
    symbol: str,
    timeframe: str,
    settings: Settings | None = None,
    max_fill_bars: int = 40,
    on_progress=None,
    usage_out: dict | None = None,
    exec_bars_asc: list[KlineBar] | None = None,
    exec_timeframe: str = "5m",
) -> list[dict]:
    """Run stage1+stage2 at each index. `on_progress(done, total, text)` optional."""
    from pa_agent.ai.client_factory import create_ai_client
    from pa_agent.ai.json_validator import JsonValidator
    from pa_agent.ai.prompt_assembler import PromptAssembler
    from pa_agent.ai.router import route_strategy_files
    from pa_agent.orchestrator.two_stage import TwoStageOrchestrator
    from pa_agent.records.experience_reader import ExperienceReader
    from pa_agent.records.pending_writer import PendingWriter
    from pa_agent.util.threading import CancelToken

    settings = settings or load_settings(SETTINGS_JSON_PATH)
    warmup = int(settings.general.analysis_bar_count or 100)
    tf_ms = _tf_ms(timeframe)
    use_exec = bool(exec_bars_asc)
    exec_tf_ms = _tf_ms(exec_timeframe) if use_exec else tf_ms
    fill_cap = scale_fill_bars(tf_ms, exec_tf_ms, max_fill_bars) if use_exec else max_fill_bars
    exp = ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=logger)
    client = create_ai_client(settings.provider, logger_=logger)
    asm = PromptAssembler(
        PROMPT_DIR,
        exp,
        prompt_settings=settings.prompt,
        risk_settings=getattr(settings, "risk", None),
    )
    validator = JsonValidator(settings)
    rows: list[dict] = []
    busy_until = 0

    with tempfile.TemporaryDirectory() as tmp:
        pending = PendingWriter(
            pending_dir=Path(tmp),
            api_key=settings.provider.api_key,
            logger=logger,
        )
        orch = TwoStageOrchestrator(
            client=client,
            assembler=asm,
            router=route_strategy_files,
            validator=validator,
            pending_writer=pending,
            exp_reader=exp,
            settings=settings,
        )
        cancel = CancelToken()
        total = len(indices)
        for n, idx in enumerate(indices, start=1):
            bar = bars_asc[idx]
            when = _iso(int(bar.ts_open))
            if on_progress:
                on_progress(n, total, when)
            if int(bar.ts_open) < busy_until:
                rows.append(
                    {
                        "decision": when,
                        "direction": "",
                        "order_type": "",
                        "entry": None,
                        "stop": None,
                        "tp": None,
                        "outcome": "skipped",
                        "pnl_r": None,
                        "fill_t": "",
                        "exit_t": "",
                        "repeats": 1,
                        "tight": False,
                        "note": "上一笔持仓未结束，跳过",
                    }
                )
                continue
            if idx + 1 < warmup:
                rows.append(_blank(when, "K 线不足以分析"))
                continue
            window = list(reversed(bars_asc[idx - warmup + 1 : idx + 1]))
            now_ms = int(bar.ts_open) + tf_ms
            frame = build_analysis_frame(window, warmup, symbol, timeframe, now_ms=now_ms)
            if frame is None:
                rows.append(_blank(when, "无法组成分析窗口"))
                continue
            try:
                record = orch.submit(frame, cancel, lambda _event: None, previous_record=None)
            except Exception as exc:  # noqa: BLE001
                logger.exception("walk step failed")
                rows.append(_blank(when, f"分析失败: {exc}"))
                continue
            if getattr(record, "exception", None):
                rows.append(_blank(when, str(record.exception)))
                continue
            if usage_out is not None:
                _merge_usage_total(usage_out, getattr(record, "usage_total", None) or {})
            dec = _decision(record)
            ot = str(dec.get("order_type") or "不下单")
            direction = str(dec.get("order_direction") or "")
            if ot not in _ORDER_TYPES:
                rows.append(
                    {
                        "decision": when,
                        "direction": direction,
                        "order_type": ot,
                        "entry": None,
                        "stop": None,
                        "tp": None,
                        "outcome": "no_trade",
                        "pnl_r": None,
                        "fill_t": "",
                        "exit_t": "",
                        "repeats": 1,
                        "tight": False,
                        "note": "模型选择等待",
                    }
                )
                continue
            try:
                entry = float(dec.get("entry_price"))
                stop = float(dec.get("stop_loss_price"))
                tp = float(dec.get("take_profit_price"))
            except (TypeError, ValueError):
                rows.append(_blank(when, "模型给了订单但价格不完整"))
                continue
            risk_dist = abs(entry - stop)
            risk_cfg = settings.risk if settings is not None else load_settings(SETTINGS_JSON_PATH).risk
            min_req = min_stop_risk_required(
                risk_settings=risk_cfg,
                bars_asc=bars_asc,
                bar_index=idx,
                atr=atr14_at_index(bars_asc, idx),
            )
            if min_req > 0 and risk_dist < min_req:
                rows.append(
                    {
                        "decision": when,
                        "direction": direction,
                        "order_type": ot,
                        "entry": entry,
                        "stop": stop,
                        "tp": tp,
                        "outcome": "cancelled",
                        "pnl_r": 0.0,
                        "fill_t": "",
                        "exit_t": "",
                        "repeats": 1,
                        "tight": True,
                        "note": f"止损过窄已拒（需≥{min_req:.2f}，实际 {risk_dist:.2f}）",
                    }
                )
                continue
            if use_exec:
                forward = forward_bars_after_ms(exec_bars_asc, now_ms)
            else:
                forward = forward_closed_bars(bars_asc, after_index=idx)
            sim = simulate_trade_on_bars(
                order_type=ot,
                direction=direction,
                entry=entry,
                stop=stop,
                take_profit=tp,
                forward_bars=forward,
                max_bars_to_fill=fill_cap,
            )
            risk = abs(entry - stop)
            med = _median_range(bars_asc, idx)
            tight = bool(med > 0 and risk < 0.6 * med)
            note = sim.note or ""
            if tight and sim.outcome in (TradeOutcome.STOP, TradeOutcome.TARGET, TradeOutcome.OPEN):
                note = (note + "；" if note else "") + "止损窄于近期振幅，结果偏乐观"
            if sim.outcome in (TradeOutcome.STOP, TradeOutcome.TARGET, TradeOutcome.OPEN) and sim.exit_bar_ts:
                busy_until = int(sim.exit_bar_ts) + (exec_tf_ms if use_exec else tf_ms)
            rows.append(
                {
                    "decision": when,
                    "direction": direction,
                    "order_type": ot,
                    "entry": entry,
                    "stop": stop,
                    "tp": tp,
                    "outcome": sim.outcome.value,
                    "pnl_r": None if sim.pnl_r is None else round(float(sim.pnl_r), 3),
                    "fill_t": _iso(sim.fill_bar_ts),
                    "exit_t": _iso(sim.exit_bar_ts),
                    "repeats": 1,
                    "tight": tight,
                    "note": note,
                }
            )
    return rows


def _blank(when: str, note: str) -> dict:
    return {
        "decision": when,
        "direction": "",
        "order_type": "",
        "entry": None,
        "stop": None,
        "tp": None,
        "outcome": "no_trade",
        "pnl_r": None,
        "fill_t": "",
        "exit_t": "",
        "repeats": 1,
        "tight": False,
        "note": note,
    }
