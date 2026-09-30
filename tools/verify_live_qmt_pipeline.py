"""真实数据全链路验证：QMT 拉数 → 两阶段分析 → 落盘（含新增量化证据）。

与 ``run_live_two_stage_smoke.py`` 的区别：本脚本用**真实 QMT K线**而非合成数据，
并额外断言移植进来的两项能力确实生效：

  1. **prompt 注入**：阶段一 user prompt 含「周期量化特征」与（若有）「尖峰量化特征」
  2. **一致性告警**：模型 cycle_position 与程序证据矛盾时记录 warning
  3. **完整链路**：阶段一 → 策略路由 → 阶段二 → 落盘，事件序列完整

用法::

    python tools/verify_live_qmt_pipeline.py
    python tools/verify_live_qmt_pipeline.py --symbol 000300 --timeframe 1d
    python tools/verify_live_qmt_pipeline.py --symbol 159607 --bars 100

不写入 records/（用临时目录），无副作用。
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.ai.cycle_features import compute_cycle_features  # noqa: E402
from pa_agent.ai.deepseek_client import DeepSeekClient  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.ai.spike_detection import detect_spike  # noqa: E402
from pa_agent.config.paths import (  # noqa: E402
    EXPERIENCE_DIR,
    PROMPT_DIR,
    SETTINGS_JSON_PATH,
)
from pa_agent.config.settings import load_settings, provider_api_key_configured  # noqa: E402
from pa_agent.data.factory import create_data_source  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.util.event_bus import EventBus  # noqa: E402
from pa_agent.util.threading import CancelToken, OrchestratorEvent  # noqa: E402


def _ensure_qt_app() -> None:
    """EventBus 继承 QObject，必须先有 QApplication（无头环境用 offscreen）。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return
    if QApplication.instance() is None:
        QApplication([])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbol", default=None, help="标的代码（默认取 settings）")
    ap.add_argument("--timeframe", default=None, help="周期（默认取 settings）")
    ap.add_argument("--bars", type=int, default=100, help="分析用已收盘K线数")
    ap.add_argument("--source", default="qmt", help="数据源 kind（默认 qmt）")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    log = logging.getLogger("live_qmt")
    _ensure_qt_app()

    settings = load_settings(SETTINGS_JSON_PATH)
    if not provider_api_key_configured(settings):
        log.error("settings.json 未配置 API Key")
        return 2

    symbol = args.symbol or settings.general.last_symbol
    timeframe = args.timeframe or settings.general.last_timeframe

    print("=" * 78)
    print("真实数据全链路验证")
    print("=" * 78)
    print(f"provider : model={settings.provider.model} effort={settings.provider.reasoning_effort} "
          f"thinking={settings.provider.thinking}")
    print(f"data     : source={args.source} symbol={symbol} tf={timeframe} bars={args.bars}")
    print()

    # ── 1. 真实数据 ───────────────────────────────────────────────────────────
    ds = create_data_source(args.source)
    try:
        ds.connect()
        ds.subscribe(symbol, timeframe)
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] 数据源连接失败: {type(exc).__name__}: {exc}")
        return 2

    t_fetch = time.perf_counter()
    bars = ds.latest_snapshot(args.bars + 60)
    frame = build_analysis_frame(bars, args.bars, symbol, timeframe)
    fetch_s = time.perf_counter() - t_fetch
    if frame is None:
        print(f"[FAIL] 已收盘K线不足（拉到 {len(bars)} 根）")
        return 2
    print(f"[1/4] 数据拉取 OK  {len(frame.bars)} 根已收盘K线  ({fetch_s:.2f}s)")

    # ── 2. 程序量化证据（新增能力）───────────────────────────────────────────
    feats = compute_cycle_features(frame)
    spike = detect_spike(frame)
    print(f"[2/4] 程序量化证据")
    print(f"      cycle_features : band={feats.band} suggested={feats.suggested_cycle} "
          f"conf={feats.confidence} pivots={len(feats.pivots)}")
    print(f"      spike_detection: grade={spike.grade} dir={spike.direction} "
          f"bars={spike.bar_count} routable={spike.routable} climax={spike.climax_risk}")

    # ── 3. prompt 注入验证 ───────────────────────────────────────────────────
    asm = PromptAssembler(
        prompt_dir=PROMPT_DIR,
        experience_reader=ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=log),
        prompt_settings=settings.prompt,
    )
    msgs = asm.build_stage1(frame)
    user_prompt = msgs[1]["content"]
    has_cycle = "周期量化特征" in user_prompt
    has_spike = "尖峰量化特征" in user_prompt
    print(f"[3/4] prompt 注入验证  总字符={sum(len(m.get('content','')) for m in msgs):,}")
    print(f"      周期量化特征: {'✓ 已注入' if has_cycle else '✗ 缺失'}")
    print(f"      尖峰量化特征: {'✓ 已注入' if has_spike else '— 无尖峰（正常跳过）'}")
    if not has_cycle:
        print("[FAIL] 周期量化特征未注入 prompt —— 移植未生效")
        return 1
    print()

    # ── 4. 两阶段全链路 ──────────────────────────────────────────────────────
    print("[4/4] 两阶段分析（真实 API，请稍候）…")
    client = DeepSeekClient(settings=settings.provider, logger_=log)
    validator = JsonValidator(settings.validation)
    event_bus = EventBus()
    events: list[OrchestratorEvent] = []
    consistency_warnings: list[str] = []

    class _WarningCapture(logging.Handler):
        """捕获一致性告警（cycle_consistency / spike_consistency）。"""

        def emit(self, record: logging.LogRecord) -> None:
            msg = record.getMessage()
            if "cycle_consistency" in msg or "spike_consistency" in msg:
                consistency_warnings.append(msg)

    cap = _WarningCapture(level=logging.WARNING)
    logging.getLogger("pa_agent.ai.json_validator").addHandler(cap)

    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="pa_qmt_verify_") as tmp:
        orchestrator = TwoStageOrchestrator(
            client=client,
            assembler=asm,
            router=route_strategy_files,
            validator=validator,
            pending_writer=PendingWriter(
                pending_dir=Path(tmp),
                event_bus=event_bus,
                api_key=settings.provider.api_key,
            ),
            exp_reader=ExperienceReader(experience_dir=EXPERIENCE_DIR, logger=log),
            settings=settings,
        )

        def on_event(e: OrchestratorEvent) -> None:
            events.append(e)
            log.info("event: %s", e.name)

        record = orchestrator.submit(
            frame=frame,
            cancel_token=CancelToken(),
            on_event=on_event,
        )
    elapsed = time.perf_counter() - t0

    # ── 结果 ─────────────────────────────────────────────────────────────────
    print()
    print("=" * 78)
    print("结果")
    print("=" * 78)
    print(f"耗时      : {elapsed:.0f}s")
    print(f"事件序列  : {[e.name for e in events]}")
    print(f"record_id : {getattr(record, 'record_id', None)}")

    s1 = record.stage1_diagnosis or {}
    if s1:
        print(f"\n阶段一诊断:")
        print(f"  cycle_position = {s1.get('cycle_position')}")
        print(f"  direction      = {s1.get('direction')}")
        print(f"  gate_result    = {s1.get('gate_result')}")
        print(f"  patterns       = {s1.get('detected_patterns')}")
        print(f"  confidence     = {s1.get('diagnosis_confidence')}")
        print(f"  bar_by_bar     = {len(s1.get('bar_by_bar_summary') or [])} 条")
        print(f"  gate_trace     = {len(s1.get('gate_trace') or [])} 节点")
        # 与程序证据对照
        print(f"\n  程序证据对照:")
        print(f"    模型 cycle_position={s1.get('cycle_position')}  "
              f"程序 suggested={feats.suggested_cycle}  "
              f"{'一致' if s1.get('cycle_position') == feats.suggested_cycle else '不一致'}")
        print(f"    程序 spike={spike.grade} routable={spike.routable}")
    else:
        print("\n阶段一诊断: (无)")

    s2 = record.stage2_decision or {}
    if s2:
        dec = s2.get("decision") or {}
        print(f"\n阶段二决策:")
        print(f"  order_type      = {dec.get('order_type')}")
        print(f"  order_direction = {dec.get('order_direction')}")
        print(f"  entry/tp/sl     = {dec.get('entry_price')} / "
              f"{dec.get('take_profit_price')} / {dec.get('stop_loss_price')}")
        print(f"  strategy_files  = {record.strategy_files_used}")
    else:
        print("\n阶段二决策: (无)")

    print(f"\n一致性告警: {len(consistency_warnings)} 条")
    for w in consistency_warnings:
        print(f"  ⚠ {w[:150]}")

    if record.exception:
        print(f"\n异常: {json.dumps(record.exception, ensure_ascii=False, indent=2)[:600]}")

    # ── 判定 ─────────────────────────────────────────────────────────────────
    print()
    print("=" * 78)
    exc_type = (record.exception or {}).get("type", "")
    ok_pipeline = (
        OrchestratorEvent.Stage1Done in events
        and (OrchestratorEvent.Stage2Done in events or OrchestratorEvent.RecordSaved in events)
    )
    if exc_type == "network_error":
        print("RESULT: 网络/API 错误 —— 全链路未完成")
        return 1
    if OrchestratorEvent.Stage1Failed in events and not s1:
        print("RESULT: API 正常，阶段一校验失败")
        return 1
    if OrchestratorEvent.Stage2Failed in events:
        print("RESULT: API 正常，阶段二校验失败（阶段一已通过）")
        return 1
    if ok_pipeline:
        print("RESULT: OK —— 两阶段全链路完成")
        return 0
    print("RESULT: 链路不完整")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
