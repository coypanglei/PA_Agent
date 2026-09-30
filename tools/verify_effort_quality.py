"""reasoning_effort 质量验证：跑真实 QMT 数据的完整阶段一分析并评估质量。

用法::

    python tools/verify_effort_quality.py                 # 默认 5 个标的
    python tools/verify_effort_quality.py --symbols 159607 600519
    python tools/verify_effort_quality.py --effort low    # 临时覆盖档位

关注三类指标：
  1. **耗时**：总时长、首包延迟、输出速率
  2. **输出量**：completion tokens、reasoning 字数、content 字数
  3. **质量**：JSON 是否合法、schema 是否通过、关键字段是否齐全、
     周期结论是否与程序量化证据一致（复用 cycle_features 一致性检查）

不写入 records/，不产生副作用。
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pa_agent.ai.cycle_features import check_cycle_consistency, compute_cycle_features  # noqa: E402
from pa_agent.ai.deepseek_client import DeepSeekClient  # noqa: E402
from pa_agent.ai.json_validator import JsonValidator, Ok  # noqa: E402
from pa_agent.ai.prompt_assembler import PromptAssembler  # noqa: E402
from pa_agent.config.paths import PROMPT_DIR  # noqa: E402
from pa_agent.config.settings import load_settings  # noqa: E402
from pa_agent.data.qmt_xtdata_source import QmtXtDataSource  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402

DEFAULT_SYMBOLS: tuple[tuple[str, str], ...] = (
    ("159607", "ETF-中概互联"),
    ("600519", "白酒-贵州茅台"),
    ("300750", "电池-宁德时代"),
    ("000001", "银行-平安银行"),
    ("000300", "指数-沪深300"),
)

#: 阶段一必填字段（STAGE1_SCHEMA.required）
REQUIRED_FIELDS: tuple[str, ...] = (
    "cycle_position",
    "direction",
    "diagnosis_confidence",
    "market_phase",
    "detected_patterns",
    "key_signals",
    "htf_context",
    "entry_setup",
    "strategy_files_needed",
    "bar_by_bar_summary",
    "gate_trace",
    "gate_result",
)


def run_one(
    ds: QmtXtDataSource,
    asm: PromptAssembler,
    validator: JsonValidator,
    symbol: str,
    label: str,
    *,
    timeframe: str,
    bar_count: int,
) -> dict:
    """跑单个标的的阶段一分析，返回指标 dict。"""
    row: dict = {"symbol": symbol, "label": label, "tf": timeframe}

    ds.subscribe(symbol, timeframe)
    bars = ds.latest_snapshot(bar_count + 60)
    frame = build_analysis_frame(bars, bar_count, symbol, timeframe)
    if frame is None:
        row["error"] = "closed bars 不足"
        return row

    msgs = asm.build_stage1(frame)
    row["prompt_chars"] = sum(len(m.get("content", "")) for m in msgs)

    client = DeepSeekClient(load_settings().provider)
    state = {"first": None}
    t0 = time.perf_counter()

    def _on_reasoning(_token: str) -> None:
        if state["first"] is None:
            state["first"] = time.perf_counter() - t0

    try:
        reply = client.stream_chat(
            msgs,
            on_reasoning_token=_on_reasoning,
            on_content_token=lambda _t: None,
        )
    except Exception as exc:  # noqa: BLE001 - diag script: record and continue
        row["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        row["elapsed_s"] = time.perf_counter() - t0
        return row

    elapsed = time.perf_counter() - t0
    usage = reply.usage
    row.update(
        elapsed_s=elapsed,
        first_token_s=state["first"],
        completion_tokens=usage.completion_tokens,
        prompt_tokens=usage.prompt_tokens,
        cached_tokens=usage.cached_prompt_tokens,
        reasoning_chars=len(reply.reasoning_content or ""),
        content_chars=len(reply.content or ""),
        tok_per_s=usage.completion_tokens / elapsed if elapsed > 0 else 0.0,
    )

    # ── 质量评估 ──────────────────────────────────────────────────────────────
    result = validator.validate("stage1", reply.content or "", kline_frame=frame)
    row["valid"] = isinstance(result, Ok)

    if isinstance(result, Ok):
        obj = result.obj
        missing = [f for f in REQUIRED_FIELDS if obj.get(f) in (None, "", [])]
        row["missing_fields"] = missing
        row["cycle_position"] = obj.get("cycle_position")
        row["direction"] = obj.get("direction")
        row["gate_result"] = obj.get("gate_result")
        row["bar_count"] = len(obj.get("bar_by_bar_summary") or [])
        row["trace_count"] = len(obj.get("gate_trace") or [])
        row["confidence"] = obj.get("diagnosis_confidence")

        # 与程序量化证据对照
        try:
            feats = compute_cycle_features(frame)
            row["prog_cycle"] = feats.suggested_cycle
            row["prog_conf"] = feats.confidence
            row["consistency"] = check_cycle_consistency(obj, frame)
        except (TypeError, ValueError, AttributeError) as exc:
            row["consistency"] = [f"量化证据计算失败: {exc}"]
    else:
        row["error"] = f"校验失败 category={result.category}: {result.message[:120]}"
        row["raw_head"] = (reply.content or "")[:200]

    return row


def report(rows: list[dict], effort: str) -> int:
    ok = [r for r in rows if "error" not in r]
    bad = [r for r in rows if "error" in r]

    print("=" * 96)
    print(f"reasoning_effort = {effort}   共 {len(rows)} 例，成功 {len(ok)}，失败 {len(bad)}")
    print("=" * 96)

    if ok:
        print(f"{'代码':<8}{'名称':<16}{'耗时s':>7}{'首包s':>7}{'compl':>7}{'reason字':>9}"
              f"{'content字':>10}{'tok/s':>7}{'周期':>16}{'闸门':>9}")
        print("-" * 96)
        for r in ok:
            print(
                f"{r['symbol']:<8}{r['label']:<16}{r['elapsed_s']:>7.0f}"
                f"{(r.get('first_token_s') or 0):>7.1f}{r.get('completion_tokens',0):>7,}"
                f"{r.get('reasoning_chars',0):>9,}{r.get('content_chars',0):>10,}"
                f"{r.get('tok_per_s',0):>7.1f}{str(r.get('cycle_position')):>16}"
                f"{str(r.get('gate_result')):>9}"
            )

    if bad:
        print()
        for r in bad:
            print(f"[失败] {r['symbol']} {r['label']}: {r['error']}")

    if not ok:
        return 1

    print()
    print("=" * 96)
    print("汇总")
    print("=" * 96)
    elapsed = [r["elapsed_s"] for r in ok]
    print(f"耗时     ：中位 {statistics.median(elapsed):.0f}s  "
          f"min {min(elapsed):.0f}s  max {max(elapsed):.0f}s  合计 {sum(elapsed):.0f}s")
    comp = [r.get("completion_tokens", 0) for r in ok]
    reas = [r.get("reasoning_chars", 0) for r in ok]
    cont = [r.get("content_chars", 0) for r in ok]
    print(f"输出量   ：completion 中位 {statistics.median(comp):,.0f} tokens  "
          f"reasoning 中位 {statistics.median(reas):,.0f} 字  "
          f"content 中位 {statistics.median(cont):,.0f} 字")
    print(f"思考占比 ：{statistics.median(reas) / max(statistics.median(cont), 1):.1f}× content")
    rate = [r.get("tok_per_s", 0) for r in ok]
    print(f"输出速率 ：中位 {statistics.median(rate):.1f} tok/s")

    print()
    print("── 质量检查 ──")
    valid = sum(1 for r in ok if r.get("valid"))
    print(f"JSON 校验通过：{valid}/{len(ok)}")
    miss = [r for r in ok if r.get("missing_fields")]
    print(f"必填字段缺失：{len(miss)}/{len(ok)}")
    for r in miss:
        print(f"    {r['symbol']}: 缺 {r['missing_fields']}")
    bars = [r.get("bar_count", 0) for r in ok]
    traces = [r.get("trace_count", 0) for r in ok]
    print(f"bar_by_bar 条数：{bars}  (要求 8–12)")
    print(f"gate_trace 节点数：{traces}")

    print()
    print("── 与程序量化证据对照 ──")
    print(f"{'代码':<8}{'模型周期':<16}{'程序倾向':<16}{'一致?':<7}{'告警'}")
    print("-" * 96)
    warn_total = 0
    for r in ok:
        mc = r.get("cycle_position")
        pc = r.get("prog_cycle")
        warns = r.get("consistency") or []
        warn_total += len(warns)
        same = "是" if mc == pc else ("—" if pc is None else "否")
        first = warns[0][:60] if warns else ""
        print(f"{r['symbol']:<8}{str(mc):<16}{str(pc):<16}{same:<7}{first}")
    print(f"\n一致性告警合计：{warn_total} 条（告警不代表错误，仅提示复核）")

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="reasoning_effort 质量验证")
    ap.add_argument("--symbols", nargs="*", help="指定标的代码；缺省用内置 5 个")
    ap.add_argument("--effort", help="临时覆盖 reasoning_effort（不写回配置）")
    ap.add_argument("--timeframe", default=None)
    ap.add_argument("--bars", type=int, default=100)
    args = ap.parse_args()

    settings = load_settings()
    provider = settings.provider
    if args.effort:
        provider = provider.model_copy(update={"reasoning_effort": args.effort})
    effort = provider.reasoning_effort
    timeframe = args.timeframe or settings.general.last_timeframe or "1d"
    bar_count = args.bars

    if args.symbols:
        wanted = {s.strip() for s in args.symbols}
        targets = tuple((s, s) for s in wanted)
    else:
        targets = DEFAULT_SYMBOLS

    print(f"model={provider.model}  effort={effort}  thinking={provider.thinking}")
    print(f"timeframe={timeframe}  bars={bar_count}  symbols={len(targets)}")
    print()

    ds = QmtXtDataSource()
    try:
        ds.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"QMT 连接失败：{type(exc).__name__}: {exc}")
        return 2

    asm = PromptAssembler(PROMPT_DIR)
    validator = JsonValidator(settings.validation)

    rows: list[dict] = []
    for symbol, label in targets:
        print(f"→ 分析 {symbol} {label} ...", flush=True)
        row = run_one(
            ds, asm, validator, symbol, label,
            timeframe=timeframe, bar_count=bar_count,
        )
        rows.append(row)
        if "error" in row:
            print(f"   ✗ {row['error']}  ({row.get('elapsed_s', 0):.0f}s)")
        else:
            print(
                f"   ✓ {row['elapsed_s']:.0f}s  {row['cycle_position']}  "
                f"content={row['content_chars']:,}字  "
                f"reason={row['reasoning_chars']:,}字"
            )

    print()
    return report(rows, effort)


if __name__ == "__main__":
    raise SystemExit(main())
