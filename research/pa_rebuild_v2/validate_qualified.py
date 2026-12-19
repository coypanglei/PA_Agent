"""Frozen retrospective offline qualification validation. No settings or live I/O."""
from __future__ import annotations
from dataclasses import asdict, replace
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time
import gc
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT), str(ROOT.parent / "_pydeps")]
import numpy as np
import pandas as pd
from pa_engine.price_action.config import PAConfig
from pa_engine.price_action.reconstructed import ReconstructedConfig, prepare_reconstructed, execute_reconstructed
from pa_engine.price_action.qualified import run_qualified, execute_qualified
from pa_engine.price_action.opportunity import OpportunityConfig
from pa_engine.price_action.video_entries import VideoEntryConfig
import paired_diagnostics as paired
OUT = Path(__file__).resolve().parent
SPLITS = {"train": ("2009-01-01", "2021-01-01"), "validation": ("2021-01-01", "2024-01-01"), "test": ("2024-01-01", "2027-01-01")}
CASES = ("baseline", "qualified", "qualified2x", "compound", "compound2x")

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str, allow_nan=False) + "\n", encoding="utf-8")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load_data():
    path = ROOT / "data/history/XAUUSD_M15.parquet"
    spec_path = ROOT / "data/history/XAUUSD_spec.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    raw = pd.read_parquet(path)
    if raw.ts.isna().any() or raw.ts.duplicated().any() or not raw.ts.is_monotonic_increasing:
        raise ValueError("Unique increasing nonnull UTC millisecond ts required")
    frame = raw[["open", "high", "low", "close"]].copy()
    frame.index = pd.to_datetime(raw.ts, unit="ms", utc=True)
    frame["spread"] = raw.spread.fillna(0).to_numpy() * spec["point"]
    train = frame.loc[frame.index < pd.Timestamp("2021-01-01", tz="UTC")]
    prev = train.close.shift()
    tr = pd.concat([train.high-train.low, (train.high-prev).abs(), (train.low-prev).abs()], axis=1).max(axis=1)
    slip = float(tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean().median() * .02)
    frame["spread"] = frame.spread.clip(lower=.20)
    audit = dict(rows=len(frame), start=str(frame.index.min()), end=str(frame.index.max()),
        data_sha256=sha(path), spec_sha256=sha(spec_path), missing_spread=int(raw.spread.isna().sum()),
        zero_spread=int(raw.spread.eq(0).sum()), point=spec["point"], tick_size=spec["tick_size"],
        spread_floor=.20, slippage_train_atr_median_2pct=slip, timestamp_units="UTC milliseconds",
        spread_units="raw points * point, missing=>0, then floor")
    return frame, spec, slip, audit

def config_for(spec, slip, multiplier=1, compound=False):
    pc = PAConfig()
    ex = replace(pc.execution, initial_equity=10000. if compound else 1e9,
        risk_cash=None if compound else 100., risk_fraction=.01, slippage=slip*multiplier)
    return ReconstructedConfig(pa_config=replace(pc, execution=ex), close_at_end=True,
        entry_config=VideoEntryConfig(tick_size=spec["tick_size"], bar_duration="15min"))

def utc(value):
    t = pd.Timestamp(value)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")

def ranges(frame):
    a, b = frame.index.min(), frame.index.max()+pd.Timedelta("15min")
    return {k:(max(utc(s),a),min(utc(e),b)) for k,(s,e) in {"full":(a,b), **SPLITS}.items() if max(utc(s),a)<min(utc(e),b)}

def statistics(trades, start, end, initial_equity):
    times = pd.to_datetime(trades.exit_time, utc=True, format="mixed")
    t = trades.loc[(times>=start)&(times<end)].copy()
    r = t.r_multiple.astype(float)
    pnl = t.net_pnl.astype(float)
    before = initial_equity + float(trades.loc[times<start, "net_pnl"].sum())
    equity = pd.Series(np.r_[before, before+pnl.cumsum().to_numpy()])
    peak = equity.cummax()
    loss = -float(r[r<0].sum())
    return dict(trades=len(t), sum_r=float(r.sum()), mean_r=float(r.mean()) if len(r) else None,
        win_rate=float((r>0).mean()) if len(r) else None, profit_factor=float(r[r>0].sum())/loss if loss else None,
        closed_trade_max_drawdown_r=float((pd.Series(np.r_[0.,r.cumsum()])-pd.Series(np.r_[0.,r.cumsum()]).cummax()).min()),
        starting_closed_equity=before, ending_closed_equity=float(equity.iloc[-1]), net_pnl=float(pnl.sum()),
        closed_equity_return=float(equity.iloc[-1]/before-1), closed_equity_max_drawdown=float((equity-peak).min()),
        closed_equity_max_drawdown_fraction=float((equity/peak-1).min()),
        coverage_start=str(start), coverage_end_exclusive=str(end))

def opportunity_table(result):
    rows = [q.evidence["opportunity_audit"] for q in result.signals.itertuples() if "opportunity_audit" in q.evidence]
    return pd.DataFrame(rows)

def source_paths():
    names = ("__init__.py", "config.py", "types.py", "features.py", "strategy.py", "execution.py",
        "structural.py", "context.py", "video_entries.py", "managed_execution.py", "reconstructed.py", "qualified.py", "opportunity.py")
    return [ROOT/"pa_engine/__init__.py"]+[ROOT/"pa_engine/price_action"/p for p in names]+[Path(__file__), OUT/"test_validate_qualified.py", OUT/"paired_diagnostics.py"]

def source_hashes(extra=()):
    return {str(p.relative_to(ROOT)):sha(p) for p in [*source_paths(),*extra]}

def prepare_once(frame, config, fast=False):
    if not fast:
        return prepare_reconstructed(frame, config)
    import pa_engine.price_action.context as context_module
    from pa_engine.price_action.structural_fast import annotate_structure_fast
    original = context_module.annotate_structure
    context_module.annotate_structure = annotate_structure_fast
    try:
        return prepare_reconstructed(frame, config)
    finally:
        context_module.annotate_structure = original


def assert_nested_exact(a, b, path="root"):
    if type(a) is not type(b):
        raise AssertionError(f"Type mismatch at {path}: {type(a)} vs {type(b)}")
    if isinstance(a,dict):
        if list(a)!=list(b):
            raise AssertionError(f"Keys mismatch at {path}")
        for key in a:
            assert_nested_exact(a[key],b[key],f"{path}.{key}")
    elif isinstance(a,(tuple,list)):
        if len(a)!=len(b):
            raise AssertionError(f"Length mismatch at {path}")
        for i,(x,y) in enumerate(zip(a,b)):
            assert_nested_exact(x,y,f"{path}[{i}]")
    elif isinstance(a,(float,np.floating)) and np.isnan(a) and np.isnan(b):
        pass
    elif a!=b:
        raise AssertionError(f"Value mismatch at {path}: {a!r} vs {b!r}")

def assert_result_equal(a, b):
    for field in ("trades", "signals", "states", "features", "journal"):
        left,right=getattr(a,field),getattr(b,field)
        objects=[c for c in left if left[c].dtype==object]
        pd.testing.assert_frame_equal(left.drop(columns=objects),right.drop(columns=objects),check_exact=True)
        pd.testing.assert_index_equal(left.columns,right.columns,exact=True)
        for name in objects:
            if left[name].dtype!=right[name].dtype:
                raise AssertionError("Object column dtype mismatch")
            for i,(x,y) in enumerate(zip(left[name],right[name])):
                assert_nested_exact(x,y,f"{field}.{name}[{i}]")
    assert_nested_exact(a.summary,b.summary,"summary")


def pilot_check(frame, config, prepared):
    # Independent public reference uses the untouched slow oracle preparation.
    oracle_prepared = prepare_reconstructed(frame,config)
    for label,left,right in (("features",oracle_prepared[0],prepared[0]),("context",oracle_prepared[2],prepared[2]),("structure",oracle_prepared[3],prepared[3]),
            ("annotations.signals",oracle_prepared[1].signals,prepared[1].signals),("annotations.events",oracle_prepared[1].events,prepared[1].events),("annotations.states",oracle_prepared[1].states,prepared[1].states)):
        pd.testing.assert_frame_equal(left,right,check_exact=True)
        for name in left:
            if left[name].dtype==object:
                for i,(x,y) in enumerate(zip(left[name],right[name])):
                    assert_nested_exact(x,y,f"prepared.{label}.{name}[{i}]")
    reference = run_qualified(frame, config, OpportunityConfig())
    cached = execute_qualified(*prepared, config, OpportunityConfig())
    assert_result_equal(reference, cached)
    nan_paths=[]
    def missing_paths(a,b,path):
        if isinstance(a,dict):
            for k in a:missing_paths(a[k],b[k],path+"."+str(k))
        elif isinstance(a,(tuple,list)):
            for j,(x,y) in enumerate(zip(a,b)):missing_paths(x,y,path+"["+str(j)+"]")
        elif isinstance(a,(float,np.floating)) and np.isnan(a) and np.isnan(b):
            nan_paths.append(dict(path=path,left_type=type(a).__name__,right_type=type(b).__name__,left_value="NaN",right_value="NaN"))
    first=None
    for x,y in zip(reference.signals.itertuples(),cached.signals.itertuples()):
        if x.evidence!=y.evidence and first is None:
            first=dict(signal_id=int(x.signal_id),bar=int(x.bar),field="signals.evidence")
        missing_paths(x.evidence,y.evidence,"signals[signal_id="+str(x.signal_id)+"].evidence")
    return dict(rows=len(frame), public_reference="original structural.py, no dependency patch",
        cached="execute_qualified, explicit prepared observations", exact_fields=["trades","signals","states","features","journal","summary"],
        prepared_independent_slow_fast_exact=True,first_raw_dict_inequality=first,matching_nan_paths=nan_paths,
        comparison="same Python types and exact values recursively; only paired same-type NaN treated as missing-equal",
        trades=len(cached.trades), candidates=len(cached.signals), passed=True)


def compare_baseline(trades, dest):
    path = OUT/"reconstructed_full/context_managed_trades.csv"
    old = pd.read_csv(path, float_precision="round_trip")
    fields = [x for x in old.columns if x not in ("evidence","rule_ids","entry_time","exit_time")]
    pd.testing.assert_frame_equal(trades[fields].reset_index(drop=True), old[fields].reset_index(drop=True), check_exact=True)
    for name in ("entry_time","exit_time"):
        pd.testing.assert_series_equal(pd.to_datetime(trades[name],utc=True).astype("datetime64[ns, UTC]").reset_index(drop=True),
            pd.to_datetime(old[name],utc=True,format="mixed").astype("datetime64[ns, UTC]").reset_index(drop=True),check_names=False,check_exact=True)
    result = dict(source=str(path.relative_to(ROOT)), source_sha256=sha(path), rows=len(old),
        sum_r=float(old.r_multiple.sum()), exact_numeric_fields=fields, exact_times=True, passed=True)
    dump(dest/"baseline_alignment.json",result)
    return result


def paired_from_csv(dest, coverage):
    cases=("baseline","qualified","qualified2x")
    tables={c:pd.read_csv(dest/(c+"_trades.csv"),usecols=["exit_time","r_multiple"]) for c in cases}
    source={str((dest/(c+"_trades.csv")).relative_to(ROOT)):sha(dest/(c+"_trades.csv")) for c in cases}
    output=dict(method="calendar paired exit-time R; zero weeks retained; complete-week inference", block_length_weeks=8,
        repetitions=5000, seed=42, retrospective=True, multiple_comparisons_adjusted=False, source_sha256=source, pairs=[])
    flat=[]
    for split,(start,end) in coverage.items():
        frames={c:paired.aggregate(tables[c],start,end) for c in cases}
        for left,right in (("qualified","baseline"),("qualified2x","baseline"),("qualified2x","qualified")):
            a,b=frames[left],frames[right]
            diff=paired.paired_difference(a.r,b.r)
            mask=a.complete
            estimate=paired.bootstrap(diff[mask].to_numpy(),8,repetitions=5000,seed=42)
            row=dict(split=split,left=left,right=right,coverage_start=str(start),coverage_end_exclusive=str(end),
                calendar_weeks=len(a),complete_weeks=int(mask.sum()),partial_weeks=int((~mask).sum()),
                all_coverage_difference_r=float(diff.sum()),complete_weeks_difference_r=float(diff[mask].sum()),
                partial_weeks_difference_r=float(diff[~mask].sum()),**estimate)
            paired.close(diff.sum(),tables[left].loc[(pd.to_datetime(tables[left].exit_time,utc=True,format="mixed")>=start)&(pd.to_datetime(tables[left].exit_time,utc=True,format="mixed")<end),"r_multiple"].sum()-tables[right].loc[(pd.to_datetime(tables[right].exit_time,utc=True,format="mixed")>=start)&(pd.to_datetime(tables[right].exit_time,utc=True,format="mixed")<end),"r_multiple"].sum(),"Paired conservation")
            flat.append(row.copy())
            row["weekly_sequence"]=[dict(week=str(i),left_r=float(a.loc[i,"r"]),right_r=float(b.loc[i,"r"]),difference_r=float(v),complete=bool(mask.loc[i])) for i,v in diff.items()]
            output["pairs"].append(row)
    if source!={str((dest/(c+"_trades.csv")).relative_to(ROOT)):sha(dest/(c+"_trades.csv")) for c in cases}:
        raise RuntimeError("Paired CSV inputs changed")
    dump(dest/"paired.json",output)
    pd.DataFrame(flat).to_csv(dest/"paired.csv",index=False)
    return output

def render_report(dest, rows, pair_output, metadata):
    lines=["# Qualified 冻结机会资格回顾性验证", "", "## 范围", "",
        "真实 XAUUSD M15 共421701根。train 截止2020年，validation 为2021至2023年，test 从2024年起。历史已有多次审阅，所有分段为回顾性标签，未做阈值扫描或按test选择。连续持仓跨界，按 exit_time 归属。",
        "", "三项主要分支为 context managed 基线、qualified 基础费用、qualified 双倍费用。另以初始资金10000、每笔当前权益1%风险运行两个 qualified 复利补充。固定风险100的主要分支初始资金十亿。默认 OpportunityConfig 固定 .5R、1 average bar、20根。未知障碍拒绝。双倍费用在资格审核和成交执行两处均重新计算。",
        "", "成本沿用旧冻结假设，spread原始points乘0.01后以0.20价格地板补足，单边滑点训练段ATR中位数2%，即0.029318859692205983，双倍分支两者同时乘2。420598/421701根spread缺失或为零。未计佣金、隔夜费、保证金和逐tick路径。费用和仓位单位为研究模型。",
        "", "## 全量结果", "", "| case | 笔数 | 总R | PF | 闭合交易DD R | 终值 | 闭合权益DD |", "|---|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        if r["split"]=="full":
            pf=f"{r['profit_factor']:.4f}" if r['profit_factor'] is not None else "null"
            lines.append(f"| {r['case']} | {r['trades']} | {r['sum_r']:.6f} | {pf} | {r['closed_trade_max_drawdown_r']:.4f} | {r['ending_closed_equity']:.4f} | {r['closed_equity_max_drawdown_fraction']:.4%} |")
    lines += ["", "| case | 分段 | 笔数 | 总R | 闭合权益回报 |", "|---|---|---:|---:|---:|"]
    for r in rows:
        if r["split"]!="full":
            lines.append(f"| {r['case']} | {r['split']} | {r['trades']} | {r['sum_r']:.6f} | {r['closed_equity_return']:.4%} |")
    lines += ["", "## 日历周配对", "", "按UTC周一至下周一将净R归属平仓周。包含零周，首尾partial周单列。只对完整周配对差值执行固定8周 circular moving-block bootstrap，5000次，seed42，95% percentile CI。总差CI为均值CI乘完整周数。调用既有 paired_diagnostics 的纯CSV函数，未重跑旧48块分析。所有比较未做多重检验修正，CI依赖近似平稳和短程依赖假设。", "", "| 分段 | pair | 完整周 | 全覆盖总差R | 完整周总差R | 完整周总差95%CI |", "|---|---|---:|---:|---:|---|"]
    for p in pair_output["pairs"]:
        ci=p["sum_ci95"]
        lines.append(f"| {p['split']} | {p['left']}-{p['right']} | {p['complete_weeks']} | {p['all_coverage_difference_r']:.4f} | {p['complete_weeks_difference_r']:.4f} | [{ci[0]:.4f}, {ci[1]:.4f}] |")
    prefix=dest.name
    lines += ["", "## 审核、因果与复现", "",
        f"结果目录 [{prefix}](<{prefix}/results.json>) 内含五分支交易、完整候选紧凑表、机会audit、unknown缺失比例及首要拒绝原因、年度汇总、逐笔闭合equity、分段统计、配对逐周序列和源hash。unknown比例以 known_obstacle 真实缺失定义，独立于first-failure reason，避免因优先级掩盖。",
        "", "正式仅准备一次昂贵 context。明确在研究 prepare_once 中以 try/finally 临时替换 context.annotate_structure 为通过严格等价测试的 structural_fast，之后立即恢复。没有替换 prepare_reconstructed，没有mock正式执行。公开 execute_qualified 接收 prepared observations。状态和事件使用原确认时钟，signal-close观察在下一棒生效。5k真实2024 pilot以未patch原慢public run独立对比fast cache，trades/signals/states/features/journal及summary精确相同。全量fast本次未另跑421k慢oracle，改以当前基线逐交易数值和时间与旧完整CSV精确对齐作为回归证据。",
        "", "fast与原始结构源码、等价测试和报告的SHA-256已存 source_start/source_end 与 prep_metadata。生产默认仍使用原实现。旧源快照、旧报告和基线CSV各自保存hash且只读。源码起止必须相同才能完成。",
        "", "闭合交易DD从起始零R高水位计算，closed equity从起始权益高水位计算。两者都不包含未平仓浮亏。R算术和不是资金回报。复利结果由真实每笔1%权益风险执行，daily loss限制沿用执行器默认3%，不能根据固定R求和推算。",
        "", "不同分支成交集合与退出时点可能变化，因此配对为日历策略路径比较，不能解读成同信号的纯管理因果效果。未知空间拒绝是新增保守研究政策。合成或等价测试不验证视频逐根标注真实性，单市场多次历史审阅无法证明未来盈利。未读取settings、秘密、live或网络，未安装依赖，旧报告和旧结果未改写。",
        "", "复现先运行 test_validate_qualified.py 与独立fast等价测试，再用未存在label运行真实5k pilot，最后只运行一次full。命令详见 frozen_config.json。", ""]
    (OUT/"QUALIFIED_VALIDATION.md").write_text("\n".join(lines),encoding="utf-8")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows",type=int)
    parser.add_argument("--start")
    parser.add_argument("--label",required=True)
    parser.add_argument("--fast-prep",action="store_true")
    parser.add_argument("--pilot-check",action="store_true")
    args=parser.parse_args()
    if not args.label.replace("_","").isalnum():
        raise ValueError("Alphanumeric/underscore label required")
    dest=OUT/("qualified_"+args.label)
    dest.mkdir(exist_ok=False)
    extra=[ROOT/"pa_engine/price_action/structural_fast.py",OUT/"test_structural_fast.py",ROOT/"STRUCTURAL_FAST.md"] if args.fast_prep else []
    before=source_hashes(extra)
    dump(dest/"source_start.json",before)
    old_paths=[OUT/"reconstructed_full/source_start.json",OUT/"reconstructed_full/source_end.json",OUT/"reconstructed_full/frozen_config.json",OUT/"reconstructed_full/results.json",OUT/"reconstructed_full/context_managed_trades.csv",OUT/"RECONSTRUCTED_VALIDATION.md"]
    old_hash={str(p.relative_to(ROOT)):sha(p) for p in old_paths}
    dump(dest/"old_sources.json",dict(sha256=old_hash,original_source_start=json.loads(old_paths[0].read_text(encoding="utf-8")),original_source_end=json.loads(old_paths[1].read_text(encoding="utf-8"))))
    frame,spec,slip,audit=load_data()
    if args.start:
        frame=frame.loc[frame.index>=utc(args.start)]
    if args.rows:
        frame=frame.iloc[:args.rows].copy()
    audit.update(evaluated_rows=len(frame),evaluated_start=str(frame.index.min()),evaluated_end=str(frame.index.max()))
    dump(dest/"data_audit.json",audit)
    config=config_for(spec,slip)
    dump(dest/"frozen_config.json",dict(cases=CASES,config=asdict(config),opportunity=asdict(OpportunityConfig()),splits=SPLITS,argv=sys.argv,
        retrospective=True,parameter_selection=False,compound_initial_equity=10000.,compound_risk_fraction=.01,fast_prep=args.fast_prep))
    started=time.perf_counter()
    prepared=prepare_once(frame,config,args.fast_prep)
    features,ann,context,structure=prepared
    metadata=dict(seconds=time.perf_counter()-started,rows=len(frame),candidates=len(ann.signals),fast_prep=args.fast_prep,
        patch_scope="context.annotate_structure only during prepare; finally restored",source_hashes={str(p.relative_to(ROOT)):sha(p) for p in extra})
    dump(dest/"prep_metadata.json",metadata)
    dump(dest/"context_counts.json",context.background.value_counts().to_dict())
    print(json.dumps(dict(event="prepared",**metadata)),flush=True)
    if args.pilot_check:
        check=pilot_check(frame,config,prepared)
        dump(dest/"pilot_exact.json",check)
        print(json.dumps(dict(event="pilot_exact",**check)),flush=True)
    elif args.rows is not None:
        raise ValueError("Partial runs must perform independent public pilot check")
    summaries=[]
    base_spread=features.spread.to_numpy(copy=True)
    coverage=ranges(frame)
    for case in CASES:
        gc.collect()
        multiplier=2 if case.endswith("2x") else 1
        compound=case.startswith("compound")
        cfg=config_for(spec,slip,multiplier,compound)
        features["spread"]=base_spread*multiplier
        t0=time.perf_counter()
        result=execute_reconstructed(features,ann,cfg,context,structure) if case=="baseline" else execute_qualified(features,ann,context,structure,cfg,OpportunityConfig())
        seconds=time.perf_counter()-t0
        if case=="baseline" and len(frame)==421701:
            compare_baseline(result.trades,dest)
        result.trades.to_csv(dest/(case+"_trades.csv"),index=False)
        result.signals.drop(columns=["evidence","context_evidence"],errors="ignore").to_csv(dest/(case+"_signals.csv"),index=False)
        result.trades[["signal_id","exit_time","net_pnl","r_multiple","equity"]].to_csv(dest/(case+"_closed_equity.csv"),index=False)
        yearly=result.trades.assign(year=pd.to_datetime(result.trades.exit_time,utc=True).dt.year)
        yearly.groupby("year").agg(trades=("r_multiple","count"),sum_r=("r_multiple","sum"),net_pnl=("net_pnl","sum"),ending_equity=("equity","last")).to_csv(dest/(case+"_year.csv"))
        extra_stats={}
        if case!="baseline":
            opportunities=opportunity_table(result)
            opportunities.to_csv(dest/(case+"_opportunity.csv"),index=False)
            extra_stats=dict(opportunity_count=len(opportunities),eligible_count=int(opportunities.eligible.sum()),
                unknown_obstacle_count=int(opportunities.known_obstacle.isna().sum()),unknown_obstacle_fraction=float(opportunities.known_obstacle.isna().mean()),
                reason_counts=opportunities.reason.value_counts().to_dict(),reason_semantics="first failing rule, not exclusive data-availability labels")
        dump(dest/(case+"_execution.json"),dict(summary=result.summary,seconds=seconds,status_counts=result.signals.status.value_counts().to_dict(),status_reason_counts=result.signals.status_reason.value_counts().to_dict(),**extra_stats))
        for split,(start,end) in coverage.items():
            summaries.append(dict(case=case,split=split,**statistics(result.trades,start,end,cfg.pa_config.execution.initial_equity)))
        dump(dest/"results.json",summaries)
        print(json.dumps(dict(event="executed",case=case,seconds=seconds,trades=len(result.trades),sum_r=float(result.trades.r_multiple.sum()))),flush=True)
        del result
    pd.DataFrame(summaries).to_csv(dest/"results.csv",index=False)
    pair_output=paired_from_csv(dest,coverage)
    after=source_hashes(extra)
    old_after={str(p.relative_to(ROOT)):sha(p) for p in old_paths}
    dump(dest/"source_end.json",dict(hashes=after,matches_start=before==after,old_inputs_unchanged=old_hash==old_after))
    if before!=after or old_hash!=old_after:
        raise RuntimeError("Frozen source or old input changed")
    if len(frame)==421701:
        render_report(dest,summaries,pair_output,metadata)
    dump(dest/"complete.json",dict(success=True,total_cases=len(CASES),source_unchanged=True,old_inputs_unchanged=True,calendar_pair_splits=len(pair_output["pairs"])))
    print("Completed with frozen sources and conserved paired R",flush=True)

if __name__=="__main__":
    main()
