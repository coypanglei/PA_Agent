"""多轮稳定性验证：同一标的连续跑 N 轮，统计模型输出一致性。

背景
----
此前发现同一标的两次运行可能给出不同结论（一次限价单、一次不下单）。
6.24 新增 ``decision_continuity`` 正是为缓解此问题，其机制有三层：

1. **prompt 注入**（prompt_assembler.py:1677）——阶段二注入上一轮方案与连续性规则
2. **规范化守卫**（stage2_normalizer.py:1755）——``apply_continuity_guard`` 强制约束
3. **图表叠加**（chart_decision_overlay.py:65）——绘制上一轮方案

关键前提：``build_continuity_context`` 依赖 ``previous_record``；若为 None 则回退到
``trade_records`` CSV。**首轮无历史 → 只注入通用规则（A/B）**；从第二轮起才能
拿到上一轮方案做真实连续性约束。

因此本脚本跑两轮模式对比：

  * **isolated**：每轮都当独立分析（``previous_record=None``）→ 测模型自身波动
  * **chained** ：第二轮起带上轮记录（``previous_record=prev``）→ 测 continuity 效果

用法::

    python tools/verify_stability.py                      # 默认 5 标的 × 2 轮 × 两模式
    python tools/verify_stability.py --rounds 3
    python tools/verify_stability.py --symbols 000300 159607

不写入 records/（临时目录），无副作用。
"""
from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.ai.deepseek_client import DeepSeekClient  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.config.paths import (  # noqa: E402
    EXPERIENCE_DIR,
    PROMPT_DIR,
    SETTINGS_JSON_PATH,
)
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.data.factory import create_data_source  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.util.event_bus import EventBus  # noqa: E402
from pa_agent.util.threading import CancelToken  # noqa: E402

DEFAULT_SYMBOLS: tuple[str, ...] = ("159607", "600519", "300750", "000001", "000300")


def _ensure_qt_app() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return
    if QApplication.instance() is None:
        QApplication([])


def _fingerprint(record: object) -> dict:
    """提取用于一致性对比的关键字段。"""
    s1 = getattr(record, "stage1_diagnosis", None) or {}
    s2 = getattr(record, "stage2_decision", None) or {}
    dec = s2.get("decision") or {}
    return {
        "cycle_position": s1.get("cycle_position"),
        "direction": s1.get("direction"),
        "gate_result": s1.get("gate_result"),
        "confidence": s1.get("diagnosis_confidence"),
        "patterns": tuple(sorted(s1.get("detected_patterns") or [])),
        "order_type": dec.get("order_type"),
        "order_direction": dec.get("order_direction"),
        "entry_price": dec.get("entry_price"),
        "stop_loss": dec.get("stop_loss_price"),
        "take_profit": dec.get("take_profit_price"),
        "files": tuple(sorted(getattr(record, "strategy_files_used", None) or [])),
    }


def _fetch_bars(ds, symbol: str, timeframe: str, need: int, *, attempts: int = 3):
    """拉取 K 线，带重试。

    QMT 的 ``zmq rpc timeout`` 是**暂时性**的：长时间连续调用后 RPC 通道会短暂
    超时，但等待数秒后即可恢复（实测第 2 次尝试成功）。本脚本要连跑 20 次分析，
    必须重试，否则一次超时就会中断整轮验证。
    """
    last_exc: Exception | None = None
    for i in range(attempts):
        try:
            ds.subscribe(symbol, timeframe)
            return ds.latest_snapshot(need)
        except Exception as exc:  # noqa: BLE001 - diag script: retry then report
            last_exc = exc
            if i + 1 < attempts:
                time.sleep(12)
    raise last_exc  # type: ignore[misc]


def run_once(
    *,
    ds,
    asm,
    validator,
    settings,
    symbol: str,
    timeframe: str,
    bar_count: int,
    previous_record=None,
) -> tuple[dict, float, object]:
    """跑一次完整两阶段，返回 (指纹, 耗时, record)。"""
    try:
        bars = _fetch_bars(ds, symbol, timeframe, bar_count + 60)
    except Exception as exc:  # noqa: BLE001 - diag script: record and continue
        return {"error": f"fetch:{type(exc).__name__}"}, 0.0, None

    frame = build_analysis_frame(bars, bar_count, symbol, timeframe)
    if frame is None:
        return {"error": "closed bars 不足"}, 0.0, None

    client = DeepSeekClient(settings=settings.provider)
    event_bus = EventBus()
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="pa_stab_") as tmp:
        orch = TwoStageOrchestrator(
            client=client,
            assembler=asm,
            router=route_strategy_files,
            validator=validator,
            pending_writer=PendingWriter(
                pending_dir=Path(tmp), event_bus=event_bus, api_key=settings.provider.api_key
            ),
            exp_reader=ExperienceReader(experience_dir=EXPERIENCE_DIR),
            settings=settings,
        )
        record = orch.submit(
            frame=frame,
            cancel_token=CancelToken(),
            on_event=lambda _e: None,
            previous_record=previous_record,
        )
    elapsed = time.perf_counter() - t0

    fp = _fingerprint(record)
    exc = getattr(record, "exception", None) or {}
    if exc.get("type"):
        fp["error"] = str(exc.get("type"))
    return fp, elapsed, record


def _stability(rounds: list[dict], key: str) -> tuple[int, int]:
    """返回 (唯一值数, 总轮数)，排除 error 轮。"""
    vals = [r.get(key) for r in rounds if "error" not in r]
    vals = [v for v in vals if v is not None]
    if not vals:
        return 0, 0
    return len(set(map(str, vals))), len(vals)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", nargs="*", default=list(DEFAULT_SYMBOLS))
    ap.add_argument("--timeframe", default="1d")
    ap.add_argument("--bars", type=int, default=100)
    ap.add_argument("--rounds", type=int, default=2, help="每个模式跑几轮")
    ap.add_argument("--mode", choices=["isolated", "chained", "both"], default="both")
    ap.add_argument("--source", default="qmt")
    args = ap.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    _ensure_qt_app()

    settings = load_settings(SETTINGS_JSON_PATH)
    asm = PromptAssembler(
        prompt_dir=PROMPT_DIR,
        experience_reader=ExperienceReader(experience_dir=EXPERIENCE_DIR),
        prompt_settings=settings.prompt,
    )
    validator = JsonValidator(settings.validation)
    ds = create_data_source(args.source)
    ds.connect()

    modes = ["isolated", "chained"] if args.mode == "both" else [args.mode]
    all_results: dict[str, dict[str, list[dict]]] = {}

    for mode in modes:
        print()
        print("=" * 100)
        print(f"模式：{mode}   （{args.rounds} 轮/标的，{'每轮独立' if mode == 'isolated' else '第二轮起带上轮记录'}）")
        print("=" * 100)
        all_results[mode] = {}
        for symbol in args.symbols:
            rounds: list[dict] = []
            prev = None
            for i in range(args.rounds):
                fp, elapsed, rec = run_once(
                    ds=ds, asm=asm, validator=validator, settings=settings,
                    symbol=symbol, timeframe=args.timeframe, bar_count=args.bars,
                    previous_record=(prev if mode == "chained" else None),
                )
                fp["_elapsed"] = round(elapsed)
                fp["_round"] = i + 1
                rounds.append(fp)
                # 单轮失败不中断整轮验证：记录后继续，汇总时按有效轮统计。
                prev = rec if (mode == "chained" and rec is not None) else prev
                ot = fp.get("order_type", fp.get("error", "?"))
                od = fp.get("order_direction")
                print(
                    f"  {symbol} 第{i+1}轮: {elapsed:>5.0f}s  "
                    f"cycle={str(fp.get('cycle_position')):<16} "
                    f"dir={str(fp.get('direction')):<8} "
                    f"order={str(ot):<8} {str(od or ''):<4} "
                    f"entry={fp.get('entry_price')}",
                    flush=True,
                )
            all_results[mode][symbol] = rounds

    # ── 汇总 ──────────────────────────────────────────────────────────────
    print()
    print("=" * 100)
    print("稳定性汇总（唯一值数 / 有效轮数；1/N = 完全一致）")
    print("=" * 100)
    keys = ["cycle_position", "direction", "gate_result", "order_type", "order_direction"]
    for mode in modes:
        print(f"\n--- {mode} ---")
        header = f"{'标的':<9}" + "".join(f"{k:>18}" for k in keys) + f"{'耗时中位':>10}"
        print(header)
        for symbol in args.symbols:
            rounds = all_results[mode][symbol]
            cells = []
            for k in keys:
                u, n = _stability(rounds, k)
                cells.append(f"{u}/{n}" if n else "—")
            el = [r["_elapsed"] for r in rounds if "_elapsed" in r]
            med = f"{statistics.median(el):.0f}s" if el else "—"
            print(f"{symbol:<9}" + "".join(f"{c:>18}" for c in cells) + f"{med:>10}")

        # 全局统计
        print(f"\n  全局一致率：")
        for k in keys:
            uniq, tot = 0, 0
            for symbol in args.symbols:
                u, n = _stability(all_results[mode][symbol], k)
                uniq += u
                tot += n
            if tot:
                print(f"    {k:<18} 唯一值合计 {uniq}/{tot}  ({uniq/tot*100:.0f}%)")
        el = [r["_elapsed"] for s in args.symbols for r in all_results[mode][s] if "_elapsed" in r]
        if el:
            print(f"    耗时：中位 {statistics.median(el):.0f}s  min {min(el):.0f}s  max {max(el):.0f}s")

    # ── 两模式对比 ────────────────────────────────────────────────────────
    if len(modes) == 2:
        print()
        print("=" * 100)
        print("两模式对比：chained 是否比 isolated 更稳定？（唯一值更少 = 更稳定）")
        print("=" * 100)
        print(f"{'标的':<9}{'字段':<18}{'isolated':>12}{'chained':>12}{'改善':>8}")
        for symbol in args.symbols:
            for k in ("cycle_position", "direction", "order_type"):
                u1, n1 = _stability(all_results["isolated"][symbol], k)
                u2, n2 = _stability(all_results["chained"][symbol], k)
                if not n1 or not n2:
                    continue
                delta = u1 - u2
                mark = "✓" if delta > 0 else ("" if delta == 0 else "✗")
                print(f"{symbol:<9}{k:<18}{f'{u1}/{n1}':>12}{f'{u2}/{n2}':>12}{mark:>8}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
