"""QMT 真实数据验证：周期量化特征（cycle_features）阈值校准.

用法::

    python tools/validate_cycle_features_qmt.py
    python tools/validate_cycle_features_qmt.py --window 40 --k 0.5

目的：用真实 A 股 K 线检验 ``pa_agent.ai.cycle_features`` 的两组阈值是否合理：

  1. 回撤带阈值 30% / 50% / 78.6%  —— 真实数据落点分布
  2. 通道线 R² 阈值 0.85、斜率差 30% —— 能否有效区分可画/不可画
  3. ATR 系数 k（枢轴噪声过滤）     —— 不同 k 对枢轴数与结论的影响

不依赖 pytest，直接读 QMT（需大 QMT RPC 可用）。
"""
from __future__ import annotations

import argparse
import statistics
import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pa_agent.ai.cycle_features import (  # noqa: E402
    compute_cycle_features,
    find_swing_points,
    segment_pullback_depths,
)
from pa_agent.data.qmt_xtdata_source import QmtXtDataSource  # noqa: E402
from pa_agent.data.snapshot import build_analysis_frame  # noqa: E402

#: 覆盖不同行业与市值：ETF / 白酒 / 银行 / 保险 / 新能源 / 指数
SYMBOLS: tuple[tuple[str, str], ...] = (
    ("159607", "ETF-中概互联"),
    ("510300", "ETF-沪深300"),
    ("600519", "白酒-贵州茅台"),
    ("000858", "白酒-五粮液"),
    ("000001", "银行-平安银行"),
    ("600036", "银行-招商银行"),
    ("601318", "保险-中国平安"),
    ("300750", "电池-宁德时代"),
    ("002594", "汽车-比亚迪"),
    ("600900", "电力-长江电力"),
    ("601899", "有色-紫金矿业"),
    ("000300", "指数-沪深300"),
    ("000905", "指数-中证500"),
    ("000016", "指数-上证50"),
)

TIMEFRAMES: tuple[str, ...] = ("1d",)


def _fmt(value: float | None, digits: int = 3) -> str:
    return "None" if value is None else f"{value:.{digits}f}"


def collect(ds: QmtXtDataSource, window: int, k: float, bar_count: int) -> list[dict]:
    rows: list[dict] = []
    for symbol, label in SYMBOLS:
        for tf in TIMEFRAMES:
            try:
                ds.subscribe(symbol, tf)
                bars = ds.latest_snapshot(bar_count + 60)
                frame = build_analysis_frame(bars, bar_count, symbol, tf)
                if frame is None:
                    rows.append({"symbol": symbol, "label": label, "tf": tf, "error": "closed bars 不足"})
                    continue
                feats = compute_cycle_features(frame, window=window, k=k)
                rows.append(
                    {
                        "symbol": symbol,
                        "label": label,
                        "tf": tf,
                        "pivots": len(feats.pivots),
                        "band": feats.band,
                        "suggested": feats.suggested_cycle,
                        "conf": feats.confidence,
                        "median": feats.pullback.median,
                        "latest": feats.pullback.latest,
                        "count": feats.pullback.count,
                        "hh_hl": feats.legs.hh_hl_groups,
                        "ll_lh": feats.legs.ll_lh_groups,
                        "r2h": feats.fit.r2_high,
                        "r2l": feats.fit.r2_low,
                        "sdiff": feats.fit.slope_diff_rel,
                        "drawable": feats.fit.drawable,
                    }
                )
            except Exception as exc:  # noqa: BLE001 - diag script: report, don't abort
                rows.append(
                    {
                        "symbol": symbol,
                        "label": label,
                        "tf": tf,
                        "error": f"{type(exc).__name__}: {str(exc)[:120]}",
                    }
                )
    return rows


def report(rows: list[dict], window: int, k: float) -> None:
    ok = [r for r in rows if "error" not in r]
    failed = [r for r in rows if "error" in r]

    print("=" * 78)
    print(f"逐品种明细  (window={window}, k={k}, 共 {len(rows)} 例，成功 {len(ok)})")
    print("=" * 78)
    head = f"{'代码':<8}{'名称':<16}{'枢轴':>4}{'回撤中位':>9}{'段数':>5}{'带':>8}{'倾向':>16}{'置信':>6}{'R²高':>7}{'可画':>6}"
    print(head)
    print("-" * 78)
    for r in sorted(ok, key=lambda x: (x["median"] is None, x["median"])):
        print(
            f"{r['symbol']:<8}{r['label']:<16}{r['pivots']:>4}"
            f"{_fmt(r['median']):>9}{r['count']:>5}{str(r['band']):>8}"
            f"{str(r['suggested']):>16}{r['conf']:>6.2f}{_fmt(r['r2h'], 2):>7}"
            f"{('是' if r['drawable'] else '否'):>6}"
        )
    for r in failed:
        print(f"{r['symbol']:<8}{r['label']:<16}  ERROR: {r['error']}")

    if not ok:
        return

    print()
    print("=" * 78)
    print("统计")
    print("=" * 78)

    medians = [r["median"] for r in ok if r["median"] is not None]
    if medians:
        print(f"回撤中位数：min={min(medians):.3f}  中位={statistics.median(medians):.3f}  max={max(medians):.3f}")

    bands = Counter(r["band"] for r in ok if r["band"])
    print("回撤带分布：" + "  ".join(f"{b}={n}" for b, n in bands.most_common()))

    sugg = Counter(r["suggested"] for r in ok if r["suggested"])
    print("程序倾向分布：" + "  ".join(f"{s}={n}" for s, n in sugg.most_common()))

    legs = Counter((r["hh_hl"], r["ll_lh"]) for r in ok)
    print("波段组数 (HH+HL, LL+LH) 分布：" + "  ".join(f"{k_}={n}" for k_, n in legs.most_common(6)))

    # 关键：结构 vs 回撤谁在主导
    structure_ge3 = [r for r in ok if r["hh_hl"] >= 3 or r["ll_lh"] >= 3]
    print(f"\n波段组数 ≥3（框架的通道确认门槛）：{len(structure_ge3)}/{len(ok)} 例")
    if structure_ge3:
        for r in structure_ge3:
            print(f"    {r['symbol']} {r['label']}: HH+HL={r['hh_hl']} LL+LH={r['ll_lh']} "
                  f"回撤={_fmt(r['median'])} → {r['suggested']}")

    print(f"\n可画通道线：{sum(1 for r in ok if r['drawable'])}/{len(ok)} 例")
    fits = [r for r in ok if r["r2h"] is not None]
    if fits:
        from pa_agent.ai.cycle_features import PARALLEL_SLOPE_TOL, R2_THRESHOLD

        r2h = [r["r2h"] for r in fits]
        r2l = [r["r2l"] for r in fits]
        sdiff = [r["sdiff"] for r in fits]
        print(f"  R²(高轨)：min={min(r2h):.2f} 中位={statistics.median(r2h):.2f} max={max(r2h):.2f}")
        print(f"  R²(低轨)：min={min(r2l):.2f} 中位={statistics.median(r2l):.2f} max={max(r2l):.2f}")
        print(f"  斜率差  ：min={min(sdiff):.2f} 中位={statistics.median(sdiff):.2f} max={max(sdiff):.2f}")
        print(f"  当前阈值：R²>{R2_THRESHOLD:.2f} 且 斜率差<{PARALLEL_SLOPE_TOL:.2f}")

        # 闸门归因：看是 R² 还是平行性在卡住
        r2_ok = [r for r in fits if r["r2h"] > R2_THRESHOLD and r["r2l"] > R2_THRESHOLD]
        par_ok = [r for r in fits if r["sdiff"] < PARALLEL_SLOPE_TOL]
        both_ok = [r for r in fits if r in r2_ok and r in par_ok]
        print(f"  仅 R² 达标      ：{len(r2_ok)}/{len(fits)}")
        print(f"  仅平行性达标    ：{len(par_ok)}/{len(fits)}")
        print(f"  两者同时达标    ：{len(both_ok)}/{len(fits)}  ← 真正决定可画线")

    pivots = [r["pivots"] for r in ok]
    print(f"\n枢轴数：min={min(pivots)} 中位={statistics.median(pivots)} max={max(pivots)}")
    print(f"  <4（不给倾向）: {sum(1 for v in pivots if v < 4)} 例")

    confs = [r["conf"] for r in ok]
    print(f"置信度：min={min(confs):.2f} 中位={statistics.median(confs):.2f} max={max(confs):.2f}")


def sensitivity(ds: QmtXtDataSource, bar_count: int) -> None:
    """k 与 window 的敏感性：看结论是否稳定。"""
    print()
    print("=" * 78)
    print("敏感性：ATR 系数 k")
    print("=" * 78)
    probe = [("159607", "1d"), ("600519", "1d"), ("300750", "1d"), ("000300", "1d")]
    frames: dict[str, object] = {}
    for sym, tf in probe:
        ds.subscribe(sym, tf)
        bars = ds.latest_snapshot(bar_count + 60)
        frame = build_analysis_frame(bars, bar_count, sym, tf)
        if frame is not None:
            frames[f"{sym} {tf}"] = frame

    print(f"{'标的':<14}" + "".join(f"{'k=' + str(k):>22}" for k in (0.0, 0.3, 0.5, 1.0, 1.5)))
    for name, frame in frames.items():
        cells = []
        for k in (0.0, 0.3, 0.5, 1.0, 1.5):
            f = compute_cycle_features(frame, window=40, k=k)
            cells.append(f"{len(f.pivots)}轴 {_fmt(f.pullback.median, 2)} {str(f.suggested_cycle)[:12]}")
        print(f"{name:<14}" + "".join(f"{c:>22}" for c in cells))

    print()
    print("=" * 78)
    print("敏感性：分析窗口 window")
    print("=" * 78)
    print(f"{'标的':<14}" + "".join(f"{'w=' + str(w):>22}" for w in (20, 30, 40, 60, 100)))
    for name, frame in frames.items():
        cells = []
        for w in (20, 30, 40, 60, 100):
            f = compute_cycle_features(frame, window=w, k=0.5)
            cells.append(f"{len(f.pivots)}轴 {_fmt(f.pullback.median, 2)} {str(f.suggested_cycle)[:12]}")
        print(f"{name:<14}" + "".join(f"{c:>22}" for c in cells))


def main() -> int:
    ap = argparse.ArgumentParser(description="QMT 真实数据验证 cycle_features 阈值")
    ap.add_argument("--window", type=int, default=40, help="分析窗口（默认 40，框架 K40-K1）")
    ap.add_argument("--k", type=float, default=0.5, help="ATR 枢轴阈值系数（默认 0.5）")
    ap.add_argument("--bars", type=int, default=100, help="分析用已收盘 K 线数（默认 100）")
    ap.add_argument("--sensitivity", action="store_true", help="额外跑 k/window 敏感性")
    args = ap.parse_args()

    ds = QmtXtDataSource()
    try:
        ds.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"QMT 连接失败：{type(exc).__name__}: {exc}")
        print("请确认大 QMT 服务与 FormulaServer 可用。")
        return 2

    rows = collect(ds, args.window, args.k, args.bars)
    report(rows, args.window, args.k)
    if args.sensitivity:
        sensitivity(ds, args.bars)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
