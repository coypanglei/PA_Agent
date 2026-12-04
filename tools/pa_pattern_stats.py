"""PA pattern win/loss stats: join backtest JSON with trade_records CSV labels."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pa_agent.backtest.desk import _csv_path, _settings_symbol_tf  # noqa: E402
from pa_agent.backtest.pattern_stats import PA_FIELDS, build_pattern_report  # noqa: E402
from pa_agent.config.paths import PROJECT_ROOT  # noqa: E402


def _print_table(title: str, rows: list[dict], columns: tuple[str, ...]) -> None:
    print(f"\n## {title}")
    if not rows:
        print("(无足够样本)")
        return
    hdr = " | ".join(columns)
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        cells = [str(r.get(c, "")) for c in columns]
        print(" | ".join(cells))


def main() -> int:
    parser = argparse.ArgumentParser(description="PA 图形 / 周期 × 回测胜负统计")
    parser.add_argument(
        "--report",
        default="report-replay-minstop.json",
        help="backtests 下的报告 JSON",
    )
    parser.add_argument("--csv", default="", help="默认 symbol_tf trade_records CSV")
    parser.add_argument("--json-out", default="", help="可选写入 JSON")
    parser.add_argument("--min-closed", type=int, default=1)
    args = parser.parse_args()

    report_path = PROJECT_ROOT / "backtests" / args.report
    if not report_path.is_file():
        print(f"找不到 {report_path}", file=sys.stderr)
        return 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    trades = report.get("trades") or []

    if args.csv:
        csv_path = Path(args.csv)
    else:
        symbol, tf, _ = _settings_symbol_tf()
        csv_path = _csv_path(symbol, tf)
    if not csv_path.is_file():
        print(f"找不到 CSV {csv_path}", file=sys.stderr)
        return 1

    out = build_pattern_report(trades, csv_path)
    summary = report.get("summary") or {}
    print(f"报告: {args.report}")
    print(f"CSV: {csv_path.name}  匹配决策分钟 {out['matched_decisions']}/{out['trade_rows']}")
    print(f"回测 closed: wins={summary.get('wins')} losses={summary.get('losses')} sum_r={summary.get('sum_r')}")

    _print_table(
        "周期位置 diag_cycle_position（按已平仓笔数排序）",
        out["by_cycle_position"],
        ("label", "closed", "wins", "losses", "win_rate", "avg_r", "sum_r"),
    )
    _print_table(
        "信号棒形态 s2_signal_bar_pattern",
        out["by_signal_pattern"],
        ("label", "closed", "wins", "losses", "win_rate", "avg_r", "sum_r"),
    )
    _print_table(
        "K 线类型 s2_bar_type",
        out["by_bar_type"],
        ("label", "closed", "wins", "losses", "win_rate", "avg_r", "sum_r"),
    )
    _print_table(
        "订单类型 order_type",
        out["by_order_type"],
        ("label", "closed", "wins", "losses", "win_rate", "avg_r", "sum_r"),
    )
    _print_table(
        "Always In s2_always_in",
        out["by_always_in"],
        ("label", "closed", "wins", "losses", "win_rate", "avg_r", "sum_r"),
    )

    combos = out["combo_lowest_win_rate"]
    print("\n## 组合（周期·形态·K型·单型，仅 closed≥2）— 按胜率从低到高")
    if not combos:
        print("(样本太少，需多积累或放宽 min_closed)")
    else:
        for r in combos[:15]:
            print(
                f"  {r['combo']}: {r['closed']}笔 "
                f"胜{r['wins']}/负{r['losses']} 胜率{r['win_rate']:.0%} "
                f"均R={r['avg_r']:+.2f} 合计R={r['sum_r']:+.2f}"
            )

    print(f"\n可用 PA 字段: {', '.join(PA_FIELDS)}")

    if args.json_out:
        path = PROJECT_ROOT / "backtests" / args.json_out
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写 {path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())