# 主 setup 候选研究比较

本轮实际运行 2024 年前 5000 根共同 M15 pilot。仅比较旧 v064 主 setup 的 raw、六过滤链 filtered 与新 sticky EMA 背景 prospective H2。排除生产账户风控、多仓、同区抑制、挂单替换和依赖旧退出结果的 limit 重入，不能视为完整 v064 的生产复刻或策略优劣结论。

## 固定协议

[driver](<run_common_comparison.py>)从已有完整候选账本与事前 stop signals 读取旧输入，不从旧 trades 选幸存者。JSONL 逐行 json.loads，整数 ID 保留，顶层时间显式 UTC 解析，嵌套证据的 epoch-ms 不做自动日期推断。

共同评价区间为全历史下标 [352015, 357015)，此前 352015 根历史用于旧候选与新 H2 的状态预热。新 H2 在完整历史至 END 上 annotate_attempts，采用 sticky EMA 研究背景，不运行结构 context。共同执行从评价起点空仓开始，仅提交该区间候选，执行下标可逆地平移，输出恢复全局下标。

- 时间索引为 UTC bar OPEN，候选在 OPEN 加 15 分钟的收盘时刻可用，最早下一根成交。
- 两个来源使用 v064 解析后的 session offset +8，收盘本地时间 09:00 含起点至 16:00 不含终点。skip_events 为空，event mask 一致为空。session 约束候选提交，来源有效期内的挂单仍可能在 session 外成交。
- 旧 raw 先应用共同 session、event、同根 dedupe，仅使用 before 几何。825 条旧账本中 260 条进入共同 raw，filtered 为原先验的 17 条，使用 after 几何。六链及其 stop-cap 复检是 raw 与 filtered 的消融差异。
- 新账本保留所有窗口内 attempts，逐条标记 non_h2、invalid、session 或 submitted。没有因未成交而删除候选。
- 固定现金风险 100，初始权益 1e9，point_value 1，单位步长及最小单位 1e-8，上限 1e9，佣金 0，目标 10R，最长持仓 40 根。关闭 opposite 强反退出及结构 trailing，不传管理计划。使用 resting_stop 的 gap 风险政策。
- 来源 spread 为 points，缺失与小于 20 points 的值先设为 20，然后只乘一次 .01，得到至少 .20 价格点差。滑点固定 0.029318859692205983。执行器独自处理 short stop 与 target 的 spread 调整，输入几何不预加点差。
- 两组均使用同一个 execute_common_fixed，共同 bid-trigger、单仓单挂单、stop-first、成交根不记有利目标、同样期末强平，expiry 共同裁至最终 END-1。期末 pending 仍独立保留。

十亿初始权益用于减少资本不足对固定风险候选比较的影响。3% UTC 日损保护仍在代码中，但相对于每笔 100 风险几乎不会起效。结果不能解释为生产日风控下的账户回报。

旧 make_signal 的 stop 有 2ATR floor，DowntrendWide 可把 filtered stop 扩至 6ATR，新 H2 则使用结构 anchor 加 ATR buffer。共同执行没有统一这些候选自身定义。旧候选已在样本内筛选，本 pilot 没有独立 holdout。

## 校验与可复核输出

[standalone tests](<test_common_comparison.py>)覆盖收盘 session 边界、下一根成交、short spread 一次、open 仍计 filled、H2 非交易候选保留及 prefix 执行。[独立 review tests](<test_common_comparison_review.py>)另覆盖非空平仓、跨 cut 挂单与未来成交、真实旧账本 ID 与 tick 精度、计数守恒。

临时 prefix cut 为全局下标 354515。prefix 执行不会将 source expiry 改成临时 cut，仍 pending 的订单不和全窗未来终态强行比较。cut 之前已知的订单终态及已平仓交易逐条严格比较。新 H2 另外重新计算完整 prehistory 的截至 cut 前缀，并逐列比较全部候选，旧提取的两个既有 prefix 结果也列入 summary。

每组输出全部 submitted signal 的执行终态及 trades，filled 包含仍 open 的 position，nonfilled 是其它终态的汇总，不能再与 expired 等重复相加。signal_id 保持来源稳定，旧 legacy_id 与 H2 original_signal_id 留在 evidence。shared_frame 保存统一 OHLC、价格 spread、特征和 eligible mask。

freeze 在正式计算前保存完整解析参数、配置、Python 与 pydantic 版本以及所有 pa_engine Python 源文件、driver、测试、adapter、旧 ledger/signals/summary、v064 JSON 与本地 parquet 的 SHA256。结束重新计算并要求完全相同。

第一份 common_comparison_pilot_20261218_freeze.json 对应一次在执行前结束的失败尝试，原因是保存 derived target 2130.45 与重算 2130.4499999999994 的浮点表示差异。原记录保留。正式重试采用新的 common_comparison_pilot_20261218_retry1 前缀，不覆盖旧输出。审计比较的 1e-9 数值容差不修改任何候选价格或执行输入。旧 ledger entry/stop 全部为 .01 tick 网格，旧 JSON 10 位小数未改变这两项价格，嵌套浮点 metadata 不声称 bitwise 原始精度。

## 已完成的真实 pilot

正式 retry1 于本机完成，进程 exit 0，用时约 125.8 秒。评价范围为 UTC 2024-01-01 23:00 至 2024-03-18 10:45 的 5000 根 OPEN，预热 352015 根。[summary](<common_comparison_pilot_20261218_retry1_summary.json>)记录真实执行结果。

| 来源 | submitted | filled / closed | nonfilled | 总 R | 平均 R | 胜率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 旧主 setup raw | 260 | 63 | 197 | -23.971179 | -0.380495 | 20.63% |
| 旧主 setup filtered | 17 | 8 | 9 | +9.658163 | +1.207270 | 75.00% |
| 新 EMA H2 | 146 | 48 | 98 | -8.967940 | -0.186832 | 31.25% |

三组均期末无 open 和 pending。raw nonfilled 为 ignored 177、expired 15、cancelled 5，filtered 为 ignored 7、expired 2，H2 为 expired 51、ignored 44、cancelled 3。三组没有执行层 rejected。R 使用各笔 net_pnl 除以执行器 planned_risk_cash，sum R 与 total cash pnl /100 因单位步长与浮点累计可有微小差异。

旧完整提取守恒为 825 = session 559 + duplicate 6 + veto 234 + stopcap 9 + pass 17，raw common 为余下 260。新完整窗口候选守恒为 2239 = non_h2 1771 + session 322 + submitted 146，invalid 为 0。

prefix cut 354515 的执行结果三组完全一致，分别比较 139、12、70 条已知终态与 30、5、23 笔已平仓交易。raw 在 cut 有一笔 open，filled 仍正确计入。这个具体 cut 没有 pending，跨 cut 尚挂单而未来成交的路径另由独立非空回归测试覆盖。H2 完整 prehistory 前缀重算逐列相同，旧两个已存在提取前缀校验也保持通过。

[source freeze](<common_comparison_pilot_20261218_retry1_freeze.json>)及 summary 中运行前后全部 source/data/old-input hashes 完全一致。[shared frame](<common_comparison_pilot_20261218_retry1_shared_frame.csv>)供独立对齐 OHLC、spread 与 mask。

完整映射分别保存在 [raw signals](<common_comparison_pilot_20261218_retry1_legacy_raw_signals.jsonl>)、[filtered signals](<common_comparison_pilot_20261218_retry1_legacy_filtered_signals.jsonl>)、[H2 signals](<common_comparison_pilot_20261218_retry1_h2_ema_signals.jsonl>)，对应 [raw trades](<common_comparison_pilot_20261218_retry1_legacy_raw_trades.jsonl>)、[filtered trades](<common_comparison_pilot_20261218_retry1_legacy_filtered_trades.jsonl>)、[H2 trades](<common_comparison_pilot_20261218_retry1_h2_ema_trades.jsonl>)。未提交候选仍在 [legacy ledger](<common_comparison_pilot_20261218_retry1_legacy_ledger.jsonl>)和 [H2 ledger](<common_comparison_pilot_20261218_retry1_h2_ledger.jsonl>)。

最终独立运行使用指定 Python 的 -I 模式，owner 单测 4/4 通过，review 单测 14/14 通过，其中新增共同 mask 对称性与跨 cut 挂单未来非空成交回归。两个后台 job 都已收集，首次执行前失败与正式 exit 0 的记录均保留，没有运行中的遗留 job。

重算旧信号与保存 JSON 的审计比较对 entry、stop、target 使用 1e-9 数值容差，ID、bar、time、expiry 仍严格相等。另由独立真实旧账本检查确认 entry/stop 精确落在 .01 tick 网格。容差不参与执行输入构造，也不对新 H2 做任何价格舍入。

本轮仅完成共同短 pilot，不扩大 full，不调目标或其它参数。filtered 只有 8 笔成交，其正收益不能外推为稳定优势。

