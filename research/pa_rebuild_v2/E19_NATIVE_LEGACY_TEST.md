# E19 第二次入场新 setup 接入旧 v064 引擎审计

## 结论

已把 E19 牛旗/熊旗的第二次恢复尝试作为**新 setup**接入旧 v064 研究引擎，而非在原 range_fade/failed_breakout 信号上加过滤。严格兼容 v064 的止损地板/上限和趋势 regime 时，5,000 根窗口中 139 条第二次尝试全部被旧的 2–3 ATR stop 范围拒绝，原策略 21 笔完全没有变化；这说明旧 setup 的几何规则会吞掉绝大多数 E19 候选，不能把“无差异”误写成“E19 规则已测试”。

按用户“可以放开”的授权，另建原生研究臂：保留 E19 结构止损，绕开旧 make_signal 的 2–3 ATR 止损范围及旧 trend_pullback 的 regime/always-in 预筛，但继续使用原 Engine 的账户日损、总风险、并发、挂单有效期、M1 撮合、旧 TP1/runner 和重入。**全历史结果不是盈利改善：2127 笔对基线 1051 笔，总 R 从 +254.8278 降到 +239.8760。** 新增的 1112 笔原生 E19 交易合计仅 +6.2389R；同时旧交易被挤出 40 笔（+23.6928R），共同旧交易的 R 也因账户资金和挂单路径改变而变化。不能把成交量翻倍解释成规则更强。

## 接入定义

- 新 setup 名：研究内部 `video_second_entry_native`；严格兼容臂使用 `trend_pullback` 别名读取旧 setup filter 名单，仅作为兼容层，没有打开旧 trend_pullback 扫描器。
- E19 source：[video_entries.py](<../../pa_engine/price_action/video_entries.py>)，只将第 2 次、`trade_eligible=True` 的 H2/L2 候选转换为 Signal；`available_close` 必须等于 legacy M15 close，`expiry_bar` 必须为下一根，故不把未收盘未来信息回填到挂单。
- 严格臂：[e19_legacy_adapter.py](<e19_legacy_adapter.py>)、[e19_scan_wrapper_extension.py](<e19_scan_wrapper_extension.py>) 先经旧 `make_signal`（v064 stop floor/cap）与旧 regime/side/always-in 检查；旧六过滤器仍在原 Engine 链中。旧 H1/周线过滤器按 setup 名单筛选，E19 是新增 label，不能称它们自动覆盖该 setup。
- 原生臂：新增 [e19_legacy_adapter.py](<e19_legacy_adapter.py>) 的 `adapt_e19_native`，直接构造旧类型 Signal，保留 E19 自己的结构 stop，绕开旧 stop floor/cap；[run_legacy_pa_overlay.py](<run_legacy_pa_overlay.py>) 只在研究进程且仅对带 `pa_native_e19_geometry` 标记的原生 Signal 临时豁免旧 Engine `_stop_cap_ok`，并在 finally 恢复。旧账户、挂单、TP1/runner、重入未改。
- E19 的 target 只存为 `pa_e19_target_reference`；EP1/runner 仍用旧 v064 R ladder。故这是一项**新入场 setup 测试**，不是完整 E19 退出规则测试。
- 结果计算沿用研究统一口径：初始权益 4000、复利、1%风险、0.10 点差上限、旧 M1 撮合与原账户风控。旧 SimBroker scaled trail 读取未收盘 M15 ATR 的已知研究局限仍在；research 数字不是实盘收益保证。

## 结果

| 窗口/臂 | 交易 | 总R | 平均R | 与基线差异 |
|---|---:|---:|---:|---|
| 2024 短窗 v064 | 21 | +0.204249 | +0.009726 | baseline |
| 2024 短窗 E19 原生 | 27 | -0.584362 | -0.021643 | 旧 21 笔逐笔完全不变；新增原生 6 笔合计 -0.788610R |
| 全历史 v064 | 1051 | +254.827752 | +0.242462 | baseline |
| 全历史 E19 原生 | 2127 | +239.875993 | +0.112777 | R 下降 14.951759；新增原生 1112 笔仅 +6.238858R |
| 全历史 E19 严格兼容 | 1053 | +253.804300 | +0.241030 | R 下降 1.023452；3 笔新 trend_pullback、1 笔旧 range_fade 被挤出 |

全历史原生臂共同成交 1011 个 trade_id，v064 独有 40 笔合计 +23.692827R，新增/独有交易 1116 笔合计 +9.657747R（其中原生 1112 笔 +6.238858R，旧 setup 在账户路径变化后额外出现 4 笔 +3.418889R）；共同 1011 笔有 324 笔 R 不同，说明新信号会改变旧账户的并发、挂单、复利和后续交易路径，不能把 R 变化全部归因于新信号自身的止损。新增原生交易平均 +0.005610R，年度正负交替；2024 年该 setup 明显拖累（年度总 R 由 -2.954 到 -10.543），2025/2026 也没有净增量。该结果是回顾性样本，历史已多次查看，不是盲测。

全历史严格兼容臂中，13539 条第二次尝试有 12940 条被旧 make_signal 止损几何/范围拒绝；599 条提交给兼容层后，527 条被旧 trend_pullback regime 拒绝、65 条被旧 always-in not-against 拒绝，剩余 7 条进入旧链并最终形成 3 笔 trend_pullback 成交（+0.518056R、-1.010540R、+2.468361R，合计 +1.975877R）。与基线相比同时少 1 笔旧 range_fade（+2.65576R），共同 1050 笔中有 105 笔 R 因账户路径变化，总 R 下降 1.023452。严格臂说明旧止损/预筛几乎没有给 E19 原生信号留下独立空间；它不是 E19 规则本身的完整表现测试。

## 拒绝/覆盖审计

短窗严格臂的候选 ledger 有 576 条注释：435 条非第二次尝试；139 条第二次尝试全部经旧止损几何和旧 setup 门检查，其中 137 条因旧止损地板/上限被拒，另外 2 条被旧 regime 门拒绝，没有新的原生 setup 成交。严格臂与旧基线的 21 笔相同。短窗原生臂有 139 条第二次尝试全部提交给旧引擎，35 条挂单、27 笔成交（含 6 笔原生），其余被旧账户、订单期限或路径阻断；旧 Veto/Blocked 计数同时改变，证明它并非只做过滤。全历史原生候选 ledger 有 39816 条非第二次尝试、13539 条第二次提交，最终形成 1112 笔原生 setup 交易；旧账户 total_risk_limit、min_lot_overshoot、max_concurrent、consecutive_losses 等阻断随账户路径变化。

## 分段和成本敏感性

按 UTC 2018-01-01 分为早、晚两段，两段均回放各自之前的历史数据用于指标/状态预热，但都从 4000 初始权益重新开始；因此 R 不能相加成一条连续资金曲线，也不构成盲测。

| 窗口/臂 | 交易 | 总R | 平均R | 与基线差异 |
|---|---:|---:|---:|---|
| 2018前 v064 | 361 | +68.878419 | +0.190799 | baseline |
| 2018前 E19 原生 | 854 | +75.141194 | +0.087987 | R +6.262776，但交易数 +493，平均R更低 |
| 2018后 v064 | 688 | +184.020617 | +0.267472 | baseline |
| 2018后 E19 原生 | 1232 | +159.720133 | +0.129643 | R -24.300484，交易数 +544 |
| 2018前 E19 严格 | 362 | +69.398655 | +0.191709 | R +0.520236，交易数 +1 |
| 2018后 E19 严格 | 689 | +182.068961 | +0.264251 | R -1.951656，交易数 +1 |


成本主口径为用户给定的 0.1 价格上限。另做 0.2 压力敏感性，仅作压力，不是通常成本假设：全历史 v064 为 1077 笔/+228.6792R，E19 原生为 2159 笔/+205.2845R，E19 严格为 1079 笔/+227.8946R（比同口径基线少 0.7846R）。0.1 口径下现金模拟（trade-level、4000 起始、复利、1%目标风险、0佣金、100倍杠杆、旧 min-lot/step/overshoot）全历史 v064 净利 +34929.34、最大回撤 3.95%；E19 原生净利 +22425.03、回撤 6.46%；E19 严格净利 33402.23、回撤 3.98。早段现金 v064/strict 为 2986.25/3008.44（回撤 4.64%/4.63%），晚段 17049.56/16561.90（3.76%/3.86%），0.2 全历史 29271.52/28890.28（4.08%/4.12%）。这是旧 money 模块对 broker 实际 sim_lots 的近似现金估值，释放资金按 trade exit 汇总，不代表实盘账户或逐 M1 净值曲线。

机器目录：原生分段 `legacy_e19_native_early`、`legacy_e19_native_late`；原生 0.2 压力 `legacy_e19_native_cap020`；严格分段 `legacy_e19_strict_early`、`legacy_e19_strict_late`；严格 0.2 压力 `legacy_e19_strict_cap020`；各目录同时含同窗口 v064 基线 summary 与逐笔文件。

## 与视频理解的差距

1. **计数**：E19 原片把 H1/H2 定位为恢复尝试；本工程 `video_entries.py` 使用 counter → first → opposite → second 等研究状态与阈值，只测试简化第二次尝试，不能宣称逐图复现。
2. **入场根/信号根/成交**：视频中有信号根收盘后在其高点挂单、下一根越高成交；适配器按 legacy Signal 的 next-bar stop 和一根 expiry 运行，但是 bid-bar vs ask+spread 的盘中和约、是否用阳线作信号等仍是近似/差异，详见 [E19 审阅](<episode_reviews/E19.md>)。
3. **止损**：原片例图强调顺势回调宽止损可能放在上涨起点下方；当前离线实现用回调极值/研究 anchor，不等于作者图中的起点。原生臂保留了当前 E19 代码的止损，不代表已经正确复现视频止损。
4. **背景与选择**：原片把双底牛旗与下跌背景双底反转区分，并允许震荡背景的计数；当前背景分类、allowed_backgrounds 与旧 trend regime 都是程序代理。严格臂对 narrow/broad/breakout 背景和旧 regime 的交集筛掉大量候选。
5. **退出与风险**：本实验保留旧 v064 TP1/runner 和 reentry，未实现 E19 课程中的所有失败重置、宽止损、H3/H4 组合与目标测量。新增交易的平均 R 很低，不能据此断言课程无效，更不能宣称盈利。

## 核验与机器文件

- 隔离测试：[test_e19_legacy_adapter.py](<test_e19_legacy_adapter.py>) 8 项、[test_e19_scan_wrapper.py](<test_e19_scan_wrapper.py>) 14 项，覆盖 next-bar expiry、close time、几何保留、原生 stop cap 豁免、背景筛选、旧参数不被修改与 prefix 稳定性。统一清单 [run_checks.py](<run_checks.py>) 已纳入两项。
- 短窗输出：`legacy_e19_strict_pilot_2024q1_current`（当前冻结源码的严格对照，21笔相同、无新增原生成交）和 `legacy_e19_native_pilot_2024q1`（原生 6 笔）；全历史：`legacy_e19_native_full_010` 与 `legacy_e19_strict_full_010`；分段：`legacy_e19_native_early`、`legacy_e19_native_late`、`legacy_e19_strict_early`、`legacy_e19_strict_late`；0.2 压力：`legacy_e19_native_cap020`、`legacy_e19_strict_cap020`。每臂 trades CSV、summary、decision ledger 与 source SHA 均在该目录；当前冻结源码的 source hash 已核对一致。早期严格短窗 `legacy_e19_second_entry_pilot_2024q1_fast` 仅留作历史证据，其 3 个研究源码 hash 已因后续实现更新而过期，不作为最终源码核验依据。
- 生产代码与 v064 参数没有任何改动；该臂 output 目录均新建，未覆盖旧结果。仍未做完整音画核验、未见未来样本验证和实盘部署。
