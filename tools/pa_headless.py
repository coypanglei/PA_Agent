"""Headless PA: MT5 + two-stage LLM + inbox (no Qt GUI).

Examples::

  python tools/pa_headless.py status
  python tools/pa_headless.py once
  python tools/pa_headless.py loop --with-serve
  python tools/pa_headless.py once --model codebuddy/deepseek-v4.1-flash
"""
from __future__ import annotations

import argparse
import atexit
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.ai.client_factory import create_ai_client  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.config.paths import (  # noqa: E402
    EXPERIENCE_DIR,
    PROMPT_DIR,
    RECORDS_PENDING_DIR,
    SETTINGS_JSON_PATH,
)
from pa_agent.config.settings import load_settings, save_settings  # noqa: E402
from pa_agent.data.bar_close_wait import (  # noqa: E402
    current_forming_ts,
    forming_bar_has_closed,
    reference_now_ms,
    seconds_until_bar_closes,
)
from pa_agent.data.mt5 import MT5Source  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402
from pa_agent.mt5_bridge.exposure import should_skip_headless_analysis  # noqa: E402
from pa_agent.mt5_bridge.serve_supervisor import (  # noqa: E402
    start_mt5_serve_if_configured,
    stop_mt5_serve,
)
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.analysis_history import (  # noqa: E402
    bump_incremental_anchor_record,
    resolve_incremental_analysis,
)
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.records.token_usage_log import (  # noqa: E402
    append_analysis_token_usage,
    format_usage_summary,
)
from pa_agent.util.event_bus import EventBus  # noqa: E402
from pa_agent.util.threading import CancelToken, OrchestratorEvent  # noqa: E402

logger = logging.getLogger("pa_headless")

_LAST_RECORD = None


def _apply_model(settings, model: str | None, persist: bool) -> None:
    if not model:
        return
    settings.provider = settings.provider.model_copy(update={"model": model.strip()})
    if persist:
        full = load_settings(SETTINGS_JSON_PATH)
        full.provider = full.provider.model_copy(update={"model": model.strip()})
        save_settings(SETTINGS_JSON_PATH, full)
        logger.info("settings.json model -> %s", model)


def _load_cycle_settings(args) -> object:
    """每轮分析前重读 settings.json（DSH 改模型无需重启 headless）。"""
    settings = load_settings(SETTINGS_JSON_PATH)
    settings = settings.model_copy(deep=True)
    if getattr(args, "model", None):
        _apply_model(settings, args.model, getattr(args, "persist_model", False))
    return settings


def _build_orchestrator(settings):
    exp = ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=logger)
    client = create_ai_client(settings.provider, logger_=logger)
    asm = PromptAssembler(
        PROMPT_DIR,
        exp,
        prompt_settings=settings.prompt,
        risk_settings=getattr(settings, "risk", None),
    )
    bus = EventBus()
    pending = PendingWriter(
        pending_dir=RECORDS_PENDING_DIR,
        event_bus=bus,
        api_key=settings.provider.api_key,
    )
    return TwoStageOrchestrator(
        client=client,
        assembler=asm,
        router=route_strategy_files,
        validator=JsonValidator(settings),
        pending_writer=pending,
        exp_reader=exp,
        settings=settings,
    )


def _fetch_frame(settings):
    cfg = settings.mt5_execution
    sym = (cfg.symbol or settings.general.last_symbol or "XAUUSD").strip()
    tf = (settings.general.last_timeframe or "15m").strip()
    n = int(settings.general.analysis_bar_count or 100)
    src = MT5Source(terminal_path=cfg.terminal_path or "")
    src.connect()
    try:
        src.subscribe(sym, tf)
        bars = src.latest_snapshot(n + 2)
        now_ms = reference_now_ms(data_source=src)
        return build_analysis_frame(bars, n, sym, tf, now_ms=now_ms), sym, tf
    finally:
        src.disconnect()


def _on_event(ev: OrchestratorEvent) -> None:
    print(f"[orchestrator] {ev.name}", flush=True)


def _maybe_pushplus_notify(settings, record, sym: str, tf: str) -> None:
    """PushPlus → 微信：有单推完整卡片；观望仅在未开启 notify_on_order_only 时推摘要。"""
    try:
        from html import escape

        from pa_agent.gui.order_opportunity import has_order_opportunity
        from pa_agent.notify.pushplus_notifier import (
            pushplus_is_active,
            send_order_signal,
            send_pushplus_raw,
        )

        if not pushplus_is_active(settings):
            return
        if getattr(record, "exception", None):
            return
        s2 = getattr(record, "stage2_decision", None) or {}
        if not isinstance(s2, dict):
            return
        inner = s2.get("decision") if isinstance(s2.get("decision"), dict) else {}
        if not isinstance(inner, dict) or not inner:
            return
        thr = int(getattr(settings.general, "decision_confidence_threshold", 0) or 0)
        conf_kw = {"confidence_threshold": thr} if thr > 0 else {}
        if has_order_opportunity(inner, **conf_kw):
            ok = send_order_signal(
                decision_inner=inner,
                stage2_full=s2,
                symbol=sym,
                timeframe=tf,
                settings=settings,
            )
            if ok:
                print("[pushplus] 下单信号已推送", flush=True)
            return

        if bool(getattr(getattr(settings, "pushplus", None), "notify_on_order_only", True)):
            return

        ot = str(inner.get("order_type") or "不下单")
        tc = inner.get("trade_confidence")
        reason = (inner.get("reasoning") or "").strip().replace("\n", " ")
        if len(reason) > 120:
            reason = reason[:120] + "…"
        parts = [f"{sym} {tf}", ot]
        if tc is not None and tc != "":
            parts.append(f"把握{tc}")
        if reason:
            parts.append(reason)
        summary = " · ".join(parts)
        ok = send_pushplus_raw(
            f"PA 观望 — {sym} {tf}",
            f"<p>{escape(summary)}</p>",
            settings=settings,
        )
        if ok:
            print("[pushplus] 观望摘要已推送", flush=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("PushPlus 推送跳过: %s", exc)


def _decision_summary(record) -> str:
    raw = getattr(record, "stage2_decision", None) or {}
    dec = raw.get("decision") if isinstance(raw, dict) else {}
    if not isinstance(dec, dict):
        dec = raw if isinstance(raw, dict) else {}
    ot = dec.get("order_type") or "—"
    dr = dec.get("order_direction") or ""
    entry = dec.get("entry_price")
    if getattr(record, "exception", None):
        return f"失败: {record.exception}"
    return f"{ot} {dr} entry={entry}"


def _loop_mt5_peek(
    settings,
    sym: str,
    tf: str,
    *,
    bar_count: int,
) -> tuple[list | None, int | None]:
    """One short MT5 session: snapshot then disconnect (leaves lock for serve)."""
    cfg = settings.mt5_execution
    src = MT5Source(terminal_path=cfg.terminal_path or "")
    try:
        src.connect()
        src.subscribe(sym, tf)
        bars = src.latest_snapshot(int(bar_count) + 2)
        now_ms = reference_now_ms(data_source=src)
        return bars, now_ms
    except Exception as exc:  # noqa: BLE001
        logger.warning("MT5 peek failed: %s", exc)
        return None, None
    finally:
        try:
            src.disconnect()
        except Exception as exc:  # noqa: BLE001
            logger.debug("MT5 peek disconnect: %s", exc)


def _adaptive_loop_sleep(
    sec_until_close: int | None,
    *,
    poll: float,
    final_window_s: float = 120.0,
    idle_cap_s: float = 60.0,
    idle_wake_margin_s: float = 30.0,
) -> float:
    """Sleep longer when far from bar close; poll interval in the final window."""
    if sec_until_close is None:
        return poll
    sec = float(sec_until_close)
    if sec > final_window_s:
        return min(idle_cap_s, max(poll, sec - idle_wake_margin_s))
    if sec < poll:
        return max(1.0, sec)
    return poll


def _bump_last_record_anchor(settings) -> None:
    """Advance in-memory incremental anchor without calling the LLM."""
    global _LAST_RECORD
    threshold = int(getattr(settings.general, "incremental_max_new_bars", 10) or 0)
    if threshold <= 0:
        return
    try:
        frame, sym, tf = _fetch_frame(settings)
        if frame is None:
            return
        bumped = bump_incremental_anchor_record(
            frame,
            symbol=sym,
            timeframe=tf,
            previous_record=_LAST_RECORD,
        )
        if bumped is not None:
            _LAST_RECORD = bumped
    except Exception:
        logger.debug("incremental anchor bump failed", exc_info=True)


def run_analysis_once(settings, *, previous_record=None):
    global _LAST_RECORD
    frame, sym, tf = _fetch_frame(settings)
    if frame is None:
        raise RuntimeError("MT5 数据不足，无法组成分析窗口")
    orch = _build_orchestrator(settings)
    cancel = CancelToken()
    threshold = int(getattr(settings.general, "incremental_max_new_bars", 10) or 0)
    hint = previous_record if previous_record is not None else _LAST_RECORD
    prev, inc_n, inc_detail = resolve_incremental_analysis(
        frame,
        symbol=sym,
        timeframe=tf,
        incremental_threshold=threshold,
        previous_record=hint,
    )
    if inc_n is not None and prev is not None:
        print(f"增量 Stage1: {inc_detail}", flush=True)
    else:
        print(f"全量 Stage1: {sym} {tf} K={len(frame.bars)}", flush=True)
    print(f"分析 {sym} {tf} model={settings.provider.model}", flush=True)
    record = orch.submit(
        frame,
        cancel,
        _on_event,
        previous_record=prev,
        incremental_new_bar_count=inc_n,
    )
    _LAST_RECORD = record
    print(_decision_summary(record), flush=True)
    usage_line = format_usage_summary(getattr(record, "usage_total", None))
    print(usage_line, flush=True)
    append_analysis_token_usage(
        record,
        model=settings.provider.model,
        symbol=sym,
        timeframe=tf,
    )
    if getattr(record, "record_id", None):
        print(f"record_id={record.record_id}", flush=True)
    _maybe_pushplus_notify(settings, record, sym, tf)
    _refresh_shadow_simulations(settings, sym, tf)
    return record


def _refresh_shadow_simulations(settings, sym: str, tf: str) -> None:
    """用最新 K 线更新 pending 里正式/影子方案的 forward 模拟（不进 MT5）。"""
    if not getattr(settings.general, "shadow_scenarios_enabled", False):
        return
    bars, _now_ms = _loop_mt5_peek(
        settings,
        sym,
        tf,
        bar_count=int(settings.general.analysis_bar_count or 100),
    )
    if not bars:
        return
    try:
        from pa_agent.config.paths import RECORDS_PENDING_DIR
        from pa_agent.data.base import KlineBar
        from pa_agent.shadow.sim_refresh import refresh_recent_pending_sims

        asc = [
            KlineBar(
                seq=int(getattr(b, "seq", 0) or 0),
                ts_open=float(b.ts_open),
                open=float(b.open),
                high=float(b.high),
                low=float(b.low),
                close=float(b.close),
                volume=float(getattr(b, "volume", 0) or 0),
            )
            for b in reversed(list(bars))
        ]
        n = refresh_recent_pending_sims(
            RECORDS_PENDING_DIR,
            asc,
            limit=25,
            max_bars_to_fill=int(getattr(settings.general, "shadow_sim_forward_bars", 40) or 40),
        )
        if n:
            print(f"[shadow] 已刷新 {n} 条 pending 模拟结果（正式/影子分开统计）", flush=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("shadow sim refresh: %s", exc)


def cmd_status(_: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    print(f"model        : {settings.provider.model}")
    print(f"base_url     : {settings.provider.base_url}")
    print(f"mt5          : {settings.mt5_execution.symbol} dry_run={settings.mt5_execution.dry_run}")
    print(f"terminal     : {settings.mt5_execution.terminal_path}")
    frame, sym, tf = _fetch_frame(settings)
    k1 = frame.bars[0] if frame and frame.bars else None
    if k1:
        print(f"snapshot     : {sym} {tf} closed_bars={len(frame.bars)} K1.ts={k1.ts_open}")
    return 0


def cmd_once(args: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    settings = settings.model_copy(deep=True)
    _apply_model(settings, args.model, args.persist_model)
    if args.with_serve:
        start_mt5_serve_if_configured(settings.mt5_execution)
        atexit.register(stop_mt5_serve)
    run_analysis_once(settings)
    return 0


def cmd_loop(args: argparse.Namespace) -> int:
    settings = load_settings(SETTINGS_JSON_PATH)
    settings = settings.model_copy(deep=True)
    _apply_model(settings, args.model, args.persist_model)
    if args.with_serve:
        start_mt5_serve_if_configured(settings.mt5_execution)
        atexit.register(stop_mt5_serve)
        print("MT5 serve 已启动（inbox + trail）", flush=True)

    sym = settings.mt5_execution.symbol or settings.general.last_symbol
    tf = settings.general.last_timeframe or "15m"
    waited_ts: int | None = None
    last_closed_run_ts: int | None = None
    poll = max(2.0, float(args.poll))
    bar_count = int(settings.general.analysis_bar_count or 100)

    print(
        f"loop: {sym} {tf} poll={poll}s (final 120s) delay_after_close={args.delay}s "
        f"MT5=短连 model={settings.provider.model}",
        flush=True,
    )
    try:
        while True:
            bars, now_ms = _loop_mt5_peek(settings, sym, tf, bar_count=bar_count)
            if bars is None or now_ms is None:
                time.sleep(poll)
                continue

            forming_ts = current_forming_ts(bars, tf, now_ms=now_ms, symbol=sym)
            sec_left = (
                seconds_until_bar_closes(forming_ts, tf, now_ms=now_ms)
                if forming_ts is not None
                else None
            )

            if waited_ts is None and forming_ts is not None:
                print(f"等待 K 收盘… 约 {sec_left}s", flush=True)
                waited_ts = forming_ts

            if waited_ts is not None and forming_bar_has_closed(
                waited_ts, bars, tf, symbol=sym, now_ms=now_ms
            ):
                # New closed bar: K1 ts_open is the bar that just finished
                closed_ts = None
                if len(bars) > 1 and bars[1].closed:
                    closed_ts = int(bars[1].ts_open)
                elif len(bars) > 0 and bars[0].closed:
                    closed_ts = int(bars[0].ts_open)

                if closed_ts is not None and closed_ts != last_closed_run_ts:
                    if args.delay > 0:
                        print(f"收盘后缓冲 {args.delay}s…", flush=True)
                        time.sleep(args.delay)
                    cycle_settings = _load_cycle_settings(args)
                    cfg = cycle_settings.mt5_execution
                    skip_llm = (
                        not args.force_analysis
                        and getattr(cfg, "skip_analysis_when_exposure", True)
                    )
                    if skip_llm:
                        exp = should_skip_headless_analysis(
                            cfg, symbol=sym, root_settings=cycle_settings
                        )
                        if exp.has_exposure:
                            print(
                                f"跳过 AI 分析（省 token）：{exp.summary()}",
                                flush=True,
                            )
                            _bump_last_record_anchor(cycle_settings)
                            last_closed_run_ts = closed_ts
                            peek_bars, peek_now = _loop_mt5_peek(
                                cycle_settings, sym, tf, bar_count=3
                            )
                            if peek_bars is not None and peek_now is not None:
                                waited_ts = current_forming_ts(
                                    peek_bars, tf, now_ms=peek_now, symbol=sym
                                )
                                sec_left = (
                                    seconds_until_bar_closes(
                                        waited_ts, tf, now_ms=peek_now
                                    )
                                    if waited_ts is not None
                                    else sec_left
                                )
                            sleep_s = _adaptive_loop_sleep(sec_left, poll=poll)
                            time.sleep(sleep_s)
                            continue
                    run_analysis_once(cycle_settings)
                    last_closed_run_ts = closed_ts

                peek_bars, peek_now = _loop_mt5_peek(settings, sym, tf, bar_count=3)
                if peek_bars is not None and peek_now is not None:
                    waited_ts = current_forming_ts(
                        peek_bars, tf, now_ms=peek_now, symbol=sym
                    )
                    sec_left = (
                        seconds_until_bar_closes(waited_ts, tf, now_ms=peek_now)
                        if waited_ts is not None
                        else sec_left
                    )

            sleep_s = _adaptive_loop_sleep(sec_left, poll=poll)
            time.sleep(sleep_s)
    except KeyboardInterrupt:
        print("\n已停止", flush=True)
        return 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    p = argparse.ArgumentParser(description="PA headless (no GUI)")
    p.add_argument("--model", default="", help="覆盖本次运行的 provider.model")
    p.add_argument(
        "--persist-model",
        action="store_true",
        help="同时写入 config/settings.json",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="模型 + MT5 快照").set_defaults(func=cmd_status)
    p1 = sub.add_parser("once", help="立即跑一次两阶段分析")
    p1.add_argument("--with-serve", action="store_true", help="同时拉起 mt5 serve 子进程")
    p1.set_defaults(func=cmd_once)
    p2 = sub.add_parser("loop", help="每根 K 收盘后自动分析")
    p2.add_argument("--with-serve", action="store_true")
    p2.add_argument("--poll", type=float, default=5.0, help="轮询间隔秒")
    p2.add_argument(
        "--delay",
        type=float,
        default=20.0,
        help="收盘后额外等待（给指标/流动性稳定）",
    )
    p2.add_argument(
        "--force-analysis",
        action="store_true",
        help="有持仓时也强制跑 Stage1/2（忽略 skip_analysis_when_exposure）",
    )
    p2.set_defaults(func=cmd_loop)

    args = p.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())