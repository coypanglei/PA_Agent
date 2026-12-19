"""Calendar-paired diagnostics. Reads existing trade/result CSVs only, no strategies."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
CASES = ("ema_fixed", "context_fixed", "context_managed", "context_managed_2x")
PAIRS = (("context_managed", "context_fixed"), ("context_fixed", "ema_fixed"),
         ("context_managed_2x", "context_managed"))
SPLITS = ("full", "train", "validation", "test")
BLOCK_LENGTHS = (4, 8, 13)  # Fixed before inspecting bootstrap results.
REPETITIONS, SEED = 5000, 42
WEEK = pd.Timedelta(days=7)


def utc(value):
    value = pd.Timestamp(value)
    if value.tzinfo is None:
        raise ValueError("Explicit timezone required")
    return value.tz_convert("UTC")


def week_start(value):
    value = utc(value)
    return value.normalize() - pd.Timedelta(days=value.weekday())


def calendar(start, end):
    start, end = utc(start), utc(end)
    if end <= start:
        raise ValueError("Coverage must be nonempty")
    return pd.date_range(week_start(start), week_start(end - pd.Timedelta(nanoseconds=1)), freq="7D")


def aggregate(trades, start, end):
    """Exit-time R attribution, retaining all zero and partial calendar weeks."""
    start, end = utc(start), utc(end)
    index = calendar(start, end)
    times = pd.to_datetime(trades.exit_time, utc=True, errors="raise", format="mixed")
    values = pd.to_numeric(trades.r_multiple, errors="raise").astype(float)
    if times.isna().any() or not np.isfinite(values).all():
        raise ValueError("Missing time or nonfinite R")
    selected = (times >= start) & (times < end)
    times, values = times[selected], values[selected]
    labels = times.dt.normalize() - pd.to_timedelta(times.dt.weekday, unit="D")
    grouped = pd.DataFrame({"week": labels, "r": values}).groupby("week")["r"]
    result = pd.DataFrame({"r": grouped.sum().reindex(index, fill_value=0.0),
                           "trades": grouped.count().reindex(index, fill_value=0).astype(int),
                           "complete": (index >= start) & (index + WEEK <= end)})
    close(result.r.sum(), values.sum(), "Trade-to-week R conservation")
    return result


def paired_difference(left, right):
    for series in (left, right):
        index = series.index
        if not isinstance(index, pd.DatetimeIndex) or str(index.tz) != "UTC":
            raise ValueError("UTC DatetimeIndex required")
        if not index.is_unique or not index.is_monotonic_increasing:
            raise ValueError("Unique increasing weekly index required")
        if any(value != week_start(value) for value in index):
            raise ValueError("Monday midnight week labels required")
        if len(index) > 1 and not np.all(np.diff(index.as_unit("ns").asi8) == WEEK.value):
            raise ValueError("Contiguous calendar weeks including zeros required")
        if not np.isfinite(series.to_numpy(dtype=float)).all():
            raise ValueError("Finite paired values required")
    if not left.index.equals(right.index):
        raise ValueError("Paired indexes differ")
    return left.astype(float) - right.astype(float)


def lag1_acf(values):
    values = np.asarray(values, dtype=float)
    if values.size < 2:
        return None
    centered = values - values.mean()
    denominator = float(centered @ centered)
    return float(centered[:-1] @ centered[1:] / denominator) if denominator else None


def circular_indices(starts, block_length, n):
    if n <= 0 or block_length <= 0:
        raise ValueError("Positive n and block length required")
    starts = np.asarray(starts, dtype=int)
    expanded = (starts[..., None] + np.arange(block_length)) % n
    return expanded.reshape(*starts.shape[:-1], -1)[..., :n]


def bootstrap(values, block_length, repetitions=REPETITIONS, seed=SEED):
    """Percentile circular moving-block bootstrap on paired weekly differences."""
    values = np.asarray(values, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all():
        raise ValueError("Finite one-dimensional values required")
    if block_length < 1 or repetitions < 1:
        raise ValueError("Positive block length and repetitions required")
    n = len(values)
    count = math.ceil(n / block_length) if n else 0
    result = {"method": "iid" if block_length == 1 else "circular_moving_block",
              "block_length_weeks": block_length, "block_count_per_repeat": count,
              "n_over_block_length": n / block_length, "circular_candidate_starts": n,
              "last_block_retained_weeks": n - (count - 1) * block_length if n else 0,
              "repetitions": repetitions, "seed": seed, "ci_level": 0.95,
              "ci_method": "percentile_linear_quantile", "mean_ci95": None,
              "sum_ci95": None, "status": "empty" if not n else "ok"}
    if not n:
        return result
    rng = np.random.default_rng(seed)
    means = np.empty(repetitions)
    for offset in range(0, repetitions, 256):
        size = min(256, repetitions - offset)
        starts = rng.integers(0, n, size=(size, count))
        indices = circular_indices(starts, block_length, n)
        means[offset:offset + size] = values[indices].mean(axis=1)
    interval = np.quantile(means, [0.025, 0.975], method="linear")
    result["mean_ci95"] = interval.tolist()
    result["sum_ci95"] = (interval * n).tolist()
    return result


def close(a, b, label):
    if not np.isclose(a, b, rtol=1e-10, atol=1e-8):
        raise ValueError(f"{label}: {a} != {b}")


def build(source=BASE / "reconstructed_full"):
    source = Path(source)
    rows = json.loads((source / "results.json").read_text(encoding="utf-8"))
    lookup = {(row["case"], row["split"]): row for row in rows}
    csv_rows = pd.read_csv(source / "results.csv").set_index(["case", "split"])
    if not csv_rows.index.is_unique:
        raise ValueError("Duplicate CSV result case/split")
    required = {(case, split) for case in CASES for split in SPLITS}
    if len(rows) != len(required) or set(lookup) != required or set(csv_rows.index) != required:
        raise ValueError("Exactly four cases and four result splits required")
    files = [source / "results.json", source / "results.csv", source.parent / "RECONSTRUCTED_VALIDATION.md"]
    if not files[-1].read_text(encoding="utf-8").strip():
        raise ValueError("Existing report empty")
    trades = {}
    for case in CASES:
        path = source / f"{case}_trades.csv"
        files.append(path)
        trades[case] = pd.read_csv(path, usecols=["exit_time", "r_multiple"])
        trades[case]["exit_time"] = pd.to_datetime(trades[case].exit_time, utc=True, errors="raise")
        if trades[case].exit_time.isna().any():
            raise ValueError("Missing exit time")
    output = {"schema_version": 1, "source_directory": source.name,
        "source_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
        "analysis": {"week": "Monday 00:00 UTC to next Monday, right-open",
            "attribution": "exit_time", "inference_weeks": "complete only",
            "zero_weeks": "retained, including closures and data gaps",
            "block_lengths_fixed_before_computation": list(BLOCK_LENGTHS),
            "repetitions": REPETITIONS, "seed": SEED,
            "sum_ci": "mean CI multiplied by complete-week count",
            "acf": "sum(centered[:-1]*centered[1:])/sum(centered**2)",
            "multiple_comparisons_adjusted": False, "blind_test": False}, "splits": {}, "pairs": []}
    summaries = []
    for split in SPLITS:
        coverage = {(utc(lookup[case, split]["coverage_start"]),
                     utc(lookup[case, split]["coverage_end_exclusive"])) for case in CASES}
        if len(coverage) != 1:
            raise ValueError("Unequal case coverage")
        start, end = coverage.pop()
        frames, audits = {}, {}
        for case in CASES:
            table = trades[case]
            full = lookup[case, "full"]
            if ((table.exit_time < utc(full["coverage_start"])) |
                (table.exit_time >= utc(full["coverage_end_exclusive"]))).any():
                raise ValueError("Trade outside full coverage")
            frame = aggregate(table, start, end)
            frames[case] = frame
            row, csv = lookup[case, split], csv_rows.loc[(case, split)]
            for field in ("trades", "sum_r"):
                close(row[field], csv[field], f"CSV vs JSON {case}/{split}/{field}")
            if utc(csv.coverage_start) != start or utc(csv.coverage_end_exclusive) != end:
                raise ValueError("CSV vs JSON coverage mismatch")
            close(frame.trades.sum(), row["trades"], f"Trade count {case}/{split}")
            close(frame.r.sum(), row["sum_r"], f"Total R {case}/{split}")
            complete, partial = frame[frame.complete], frame[~frame.complete]
            audits[case] = {"trades": int(frame.trades.sum()), "sum_r": float(frame.r.sum()),
                "complete_weeks_sum_r": float(complete.r.sum()), "partial_weeks_sum_r": float(partial.r.sum()),
                "empty_complete_weeks": int((complete.trades == 0).sum()),
                "zero_net_complete_weeks": int((complete.r == 0).sum()),
                "conservation_error_r": float(frame.r.sum() - row["sum_r"])}
        first = frames[CASES[0]]
        output["splits"][split] = {"coverage_start": str(start), "coverage_end_exclusive": str(end),
            "calendar_weeks_including_partial": len(first), "complete_weeks": int(first.complete.sum()),
            "cases": audits, "partial_calendar_weeks": [{"week_start": str(week),
                "observed_start": str(max(start, week)), "observed_end_exclusive": str(min(end, week + WEEK)),
                "cases": {case: {"r": float(frames[case].loc[week, "r"]),
                    "trades": int(frames[case].loc[week, "trades"])} for case in CASES}}
                for week in first.index[~first.complete]]}
        for left, right in PAIRS:
            lf, rf = frames[left], frames[right]
            diff_all = paired_difference(lf.r, rf.r)
            diff = diff_all[first.complete]
            x = diff.to_numpy()
            pair = {"pair": f"{left}-{right}", "split": split, "left": left, "right": right,
                "complete_weeks": len(x), "zero_difference_complete_weeks": int((x == 0).sum()),
                "both_empty_complete_weeks": int(((lf.trades == 0) & (rf.trades == 0) & first.complete).sum()),
                "mean_difference_r_per_week": float(x.mean()) if len(x) else None,
                "sum_difference_r": float(x.sum()), "all_coverage_sum_difference_r": float(diff_all.sum()),
                "partial_weeks_sum_difference_r": float(diff_all[~first.complete].sum()),
                "lag1_acf_difference": lag1_acf(x), "lag1_acf_left": lag1_acf(lf.loc[first.complete, "r"]),
                "lag1_acf_right": lag1_acf(rf.loc[first.complete, "r"]),
                "weekly_sequence": [{"week_start": str(week), "complete": bool(first.loc[week, "complete"]),
                    "left_r": float(lf.loc[week, "r"]), "right_r": float(rf.loc[week, "r"]),
                    "difference_r": float(value), "left_trades": int(lf.loc[week, "trades"]),
                    "right_trades": int(rf.loc[week, "trades"])} for week, value in diff_all.items()],
                "bootstrap": [bootstrap(x, length) for length in (*BLOCK_LENGTHS, 1)]}
            close(pair["sum_difference_r"] + pair["partial_weeks_sum_difference_r"],
                  pair["all_coverage_sum_difference_r"], "Pair conservation")
            for estimate in pair["bootstrap"]:
                row = {key: value for key, value in pair.items() if key not in ("weekly_sequence", "bootstrap")}
                row.update(estimate)
                for field in ("mean_ci95", "sum_ci95"):
                    interval = row.pop(field)
                    row[field + "_low"] = interval[0] if interval else None
                    row[field + "_high"] = interval[1] if interval else None
                summaries.append(row)
            output["pairs"].append(pair)
    ending_hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    if ending_hashes != output["source_sha256"]:
        raise ValueError("Source inputs changed during diagnostics")
    output["source_hashes_unchanged_during_analysis"] = True
    return output, pd.DataFrame(summaries)


def render_report(output):
    lines = ["# 日历周配对收益诊断", "", "## 范围与方法", "",
        "只读取既有四分支交易 CSV、results JSON/CSV 与验证报告，未重跑策略、修改生产或访问 settings/live/网络。输入 SHA-256、逐周完整序列与审计见 [JSON](<paired_diagnostics.json>)，逐 pair/分段/方法结果见 [CSV](<paired_diagnostics.csv>)。",
        "",
        "以 UTC 周一00:00到下周一00:00的左闭右开区间，按 exit_time 将净 r_multiple 全额归属平仓周。先严格校验相同索引再相减。空周、节假日、数据缺口周均填零并保留。推断只用覆盖区间内完整日历周，首尾 partial 单列，并保留全部边界交易用于总 R 守恒。完整周指日历覆盖，不保证逐棒市场数据无缺口。",
        "",
        "full/train/validation/test 边界直接沿用既有结果，策略持仓连续跨界且未分段重启。边界落在周中时，该周在各分段为 partial，在 full 可能完整，所以分段完整周统计不要求可加。",
        "",
        "既有报告为各分支分别计算3000次IID区间，本轮为配对差值5000次，不能混用。4、8、13周块长在计算前固定，全部输出，不挑选最漂亮结果。每 pair/分段/块长使用 numpy default_rng(seed=42)，5000次。每次等概率抽取 ceil(n/L) 个周起点，每块连续取 L 周、索引模 n 循环，拼接后截取 n 周。已配对差值整体重抽样，保留同周配对及块内时间顺序。另列 L=1 的 IID 基线。",
        "",
        "95% percentile CI 采用样本均值的2.5%和97.5%线性分位数。sum CI 为均值CI乘固定完整周数n，表示同长度历史窗口总差的不确定性，非另一独立检验。blockcount=ceil(n/L) 是每次抽样块数，n/L 为描述性比例，均非有效独立样本数。lag1 ACF 为全样本中心化后相邻乘积之和除以全部中心平方和，常数或过短序列为 null。",
        "", "## 覆盖与守恒", "",
        "| 分段 | 起点 UTC | 终点 UTC（不含） | 完整周 | partial周 |", "|---|---|---|---:|---:|"]
    for split, detail in output["splits"].items():
        lines.append(f"| {split} | {detail['coverage_start']} | {detail['coverage_end_exclusive']} | {detail['complete_weeks']} | {len(detail['partial_calendar_weeks'])} |")
    lines += ["", "全部16个case/分段的笔数与总R均通过既有 JSON/CSV 核对，完整周加partial周等于交易总R。具体浮点误差、空周和每个partial周的四分支收益/笔数均在JSON。", "",
        "| 分段 | partial周起点 UTC | 实际覆盖 |", "|---|---|---|"]
    for split, detail in output["splits"].items():
        for part in detail["partial_calendar_weeks"]:
            lines.append(f"| {split} | {part['week_start']} | [{part['observed_start']}, {part['observed_end_exclusive']}) |")
    lines += ["", "## 逐pair区间", "", "差值为左分支减右分支，单位R。所有CI未校正多重比较。L=1为IID。", "",
        "| 分段 | pair | n | 均值差 R/周 | 总差 R | 差值lag1ACF | L | blockcount | 均值差95%CI | 总差95%CI |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for pair in output["pairs"]:
        for est in pair["bootstrap"]:
            mc, sc = est["mean_ci95"], est["sum_ci95"]
            acf = pair["lag1_acf_difference"]
            acf_text = f"{acf:.6f}" if acf is not None else "null"
            lines.append(f"| {pair['split']} | {pair['pair']} | {pair['complete_weeks']} | {pair['mean_difference_r_per_week']:.6f} | {pair['sum_difference_r']:.4f} | {acf_text} | {est['block_length_weeks']} | {est['block_count_per_repeat']} | [{mc[0]:.6f}, {mc[1]:.6f}] | [{sc[0]:.4f}, {sc[1]:.4f}] |")
    full_pair = output["pairs"][0]
    lines += ["", f"full managed-fixed 的925个完整周总差为{full_pair['sum_difference_r']:.6f}R，首尾partial周合计差为{full_pair['partial_weeks_sum_difference_r']:.6f}R，相加为全部927个覆盖周的{full_pair['all_coverage_sum_difference_r']:.6f}R。该全部覆盖值等于原始交易总R之差，完整周值仅因排除partial边界而不同，不存在守恒矛盾。全部输入SHA-256在分析结束复核不变。", "", "各分支自身lag1ACF、零差值周、双方均空周、循环起点数、末块保留长度见JSON/CSV。", "",
        "full完整925周内，managed-fixed均值差约-0.266833 R/周，三个块长区间均为负。fixed-EMA均值差约-0.166767 R/周，三个块长区间均跨零。2x-managed均值差约-0.267117 R/周，三个块长区间均为负，差值lag1ACF约0.311788，块长增大时区间变宽。test段managed-fixed均值差约+0.018338 R/周，三个块长区间均跨零。以上为未校正的回顾性描述，不据此宣称显著管理优势或稳健盈利。", "",
        "## 解释与限制", "",
        "这是日历收益配对。不同策略交易集合不同，管理改变平仓时点和后续占仓，背景也改变候选，因此不能解释为同信号纯exit贡献或因果管理效果。即使双倍费用分支笔数相同，本分析也未假定逐笔交易一一对应。",
        "",
        "全部历史已经多次使用、审阅和比较。train/validation/test只沿用历史标签，本诊断不属于盲测、前向验证或独立未见样本。三个pair、四分段与多个块长构成多个相关的回顾性比较，所有95%CI均未校正multiple comparisons，不给出经校正显著性或胜出结论。",
        "",
        "circular bootstrap依赖近似平稳和短程依赖假设，首尾循环引入人工邻接。4/8/13周是预先指定的敏感性分析，不能保证覆盖更长依赖、制度变化或估计偏差，较小lag1ACF也不能证明独立。费用2x差值仅反映冻结成本假设下的历史路径差异。",
        "",
        "沿用既有报告的固定现金风险100、40根最长持仓及远端10R目标。约99.74%历史spread缺失或为零，以0.20价格地板替代。单边滑点冻结为训练段ATR中位数的2%，即0.029318859692205983。双倍分支将点差和滑点同时乘2。未计佣金、隔夜费、保证金或逐tick路径，不能称实测历史成交成本。R为既有净收益风险倍数的算术和，不是资金收益率或复利回报。", "",
        "## 复现与测试", "",
        "脚本与测试独立于策略模块，只用现成numpy/pandas。-B避免新增pycache。测试覆盖索引、空周、UTC转换、exit_time归属、右开边界、循环块与截断、seed复现、empty/allzero及真实CSV总R守恒。", "",
        "~~~bash",
        "C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe -B research/pa_rebuild_v2/paired_diagnostics.py",
        "C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe -B -m unittest discover -s research/pa_rebuild_v2 -p test_paired_diagnostics.py -v",
        "~~~", ""]
    return "\n".join(lines)


def main():
    output, summary = build()
    (BASE / "paired_diagnostics.json").write_text(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    summary.to_csv(BASE / "paired_diagnostics.csv", index=False, float_format="%.12g")
    (BASE / "PAIRED_DIAGNOSTICS.md").write_text(render_report(output), encoding="utf-8")
    print(f"Wrote {len(output['pairs'])} pair/splits, {len(summary)} CI rows; conservation checks passed")


if __name__ == "__main__":
    main()
