"""验证缓存命中率是否为「冷启动」现象。

背景
----
UI 显示阶段一缓存命中 59%、阶段二 61%，而直接压测（thinking 关闭、max_tokens=16）
实测可达 99.8%。差异待确认：59% 是**冷启动**（首次无缓存可用），
还是 prompt 结构导致的**结构性上限**？

做法
----
用**真实生产路径**连续跑同一标的 N 轮完整两阶段：
  * ``DeepSeekClient``（thinking 开启、effort 按 settings）
  * ``TwoStageOrchestrator``（与 GUI 完全一致的调用链）
  * 用包装器捕获每次 ``stream_chat`` 的 usage

判据：
  * 若命中率呈 低→高→高（第 2 轮起显著抬升）→ **冷启动现象**，无需优化
  * 若各轮都稳定在 ~60% → **结构性上限**，需改 prompt 结构

用法::

    python tools/verify_cache_coldstart.py --symbol 159607 --rounds 3
"""
from __future__ import annotations

import argparse
import logging
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.ai.deepseek_client import DeepSeekClient  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.ai.router import route_strategy_files  # noqa: E402
from pa_agent.config.paths import EXPERIENCE_DIR, PROMPT_DIR, SETTINGS_JSON_PATH  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.data.factory import create_data_source  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402
from pa_agent.orchestrator.two_stage import TwoStageOrchestrator  # noqa: E402
from pa_agent.records.experience_reader import ExperienceReader  # noqa: E402
from pa_agent.records.pending_writer import PendingWriter  # noqa: E402
from pa_agent.util.event_bus import EventBus  # noqa: E402
from pa_agent.util.threading import CancelToken  # noqa: E402


def _ensure_qt_app() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return
    if QApplication.instance() is None:
        QApplication([])


class UsageCapture:
    """包装 DeepSeekClient，记录每次 stream_chat 的 usage。"""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.calls: list[dict] = []

    def stream_chat(self, messages, **kwargs):
        reply = self._inner.stream_chat(messages, **kwargs)
        u = getattr(reply, "usage", None)
        if u is not None:
            prompt = int(getattr(u, "prompt_tokens", 0) or 0)
            cached = int(getattr(u, "cached_prompt_tokens", 0) or 0)
            self.calls.append(
                {
                    "prompt": prompt,
                    "cached": cached,
                    "completion": int(getattr(u, "completion_tokens", 0) or 0),
                    "hit_pct": round(cached / prompt * 100, 1) if prompt else 0.0,
                }
            )
        return reply

    def __getattr__(self, name):
        # 透传其它方法（update_provider 等回退路径会用到）
        return getattr(self._inner, name)


def _fetch_bars(ds, symbol: str, timeframe: str, need: int, *, attempts: int = 3):
    """拉 K 线，带重试（QMT zmq timeout 是暂时性的）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            ds.subscribe(symbol, timeframe)
            return ds.latest_snapshot(need)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i + 1 < attempts:
                time.sleep(12)
    raise last  # type: ignore[misc]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbol", default=None)
    ap.add_argument("--timeframe", default="1d")
    ap.add_argument("--bars", type=int, default=100)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--source", default="qmt")
    args = ap.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    _ensure_qt_app()

    settings = load_settings(SETTINGS_JSON_PATH)
    symbol = args.symbol or settings.general.last_symbol
    timeframe = args.timeframe or settings.general.last_timeframe

    print("=" * 92)
    print("缓存命中率「冷启动」验证")
    print("=" * 92)
    print(f"provider : {settings.provider.model} @ {settings.provider.base_url}")
    print(f"effort   : {settings.provider.reasoning_effort}  thinking={settings.provider.thinking}")
    print(f"标的     : {symbol} {timeframe} bars={args.bars}  轮数={args.rounds}")
    print()

    ds = create_data_source(args.source)
    ds.connect()
    asm = PromptAssembler(
        prompt_dir=PROMPT_DIR,
        experience_reader=ExperienceReader(experience_dir=EXPERIENCE_DIR),
        prompt_settings=settings.prompt,
    )
    validator = JsonValidator(settings.validation)

    rows: list[dict] = []
    for r in range(1, args.rounds + 1):
        try:
            bars = _fetch_bars(ds, symbol, timeframe, args.bars + 60)
        except Exception as exc:  # noqa: BLE001
            print(f"第{r}轮: 取数失败 {type(exc).__name__}")
            break
        frame = build_analysis_frame(bars, args.bars, symbol, timeframe)
        if frame is None:
            print(f"第{r}轮: closed bars 不足")
            break

        cap = UsageCapture(DeepSeekClient(settings=settings.provider))
        event_bus = EventBus()
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="pa_cache_") as tmp:
            orch = TwoStageOrchestrator(
                client=cap,
                assembler=asm,
                router=route_strategy_files,
                validator=validator,
                pending_writer=PendingWriter(
                    pending_dir=Path(tmp), event_bus=event_bus,
                    api_key=settings.provider.api_key,
                ),
                exp_reader=ExperienceReader(experience_dir=EXPERIENCE_DIR),
                settings=settings,
            )
            record = orch.submit(
                frame=frame, cancel_token=CancelToken(), on_event=lambda _e: None
            )
        elapsed = time.perf_counter() - t0

        s1 = cap.calls[0] if len(cap.calls) > 0 else {}
        s2 = cap.calls[1] if len(cap.calls) > 1 else {}
        s1d = record.stage1_diagnosis or {}
        s2d = (record.stage2_decision or {}).get("decision") or {}

        rows.append({"round": r, "elapsed": elapsed, "s1": s1, "s2": s2})
        print(
            f"第{r}轮: {elapsed:>5.0f}s  "
            f"阶段一 hit={s1.get('hit_pct','—'):>5}% ({s1.get('cached',0):,}/{s1.get('prompt',0):,})  "
            f"阶段二 hit={s2.get('hit_pct','—'):>5}% ({s2.get('cached',0):,}/{s2.get('prompt',0):,})  "
            f"| {s1d.get('cycle_position')} / {s2d.get('order_type')}",
            flush=True,
        )

    print()
    print("=" * 92)
    print("汇总")
    print("=" * 92)
    if rows:
        print(f"{'轮次':<6}{'耗时':>8}{'阶段一命中':>12}{'阶段二命中':>12}")
        for r in rows:
            print(
                f"{r['round']:<6}{r['elapsed']:>7.0f}s"
                f"{r['s1'].get('hit_pct', 0):>11}%{r['s2'].get('hit_pct', 0):>11}%"
            )
        h1 = [r["s1"].get("hit_pct", 0) for r in rows]
        h2 = [r["s2"].get("hit_pct", 0) for r in rows]
        print()
        print(f"阶段一：首次 {h1[0]:.1f}%  →  后续中位 {statistics.median(h1[1:]):.1f}%" if len(h1) > 1 else "")
        print(f"阶段二：首次 {h2[0]:.1f}%  →  后续中位 {statistics.median(h2[1:]):.1f}%" if len(h2) > 1 else "")
        print()
        if len(h1) > 1 and statistics.median(h1[1:]) - h1[0] > 15:
            print("结论：命中率随重复调用显著抬升 → **冷启动现象**，prompt 结构无需优化。")
        elif statistics.median(h1) < 75:
            print("结论：各轮均偏低 → 可能是**结构性上限**，需检查 prompt 结构或网关缓存策略。")
        else:
            print("结论：命中率始终较高 → 缓存工作正常。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
