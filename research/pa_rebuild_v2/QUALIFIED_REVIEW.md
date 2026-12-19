# Qualified 快速只读审查

## 范围和结论

只读审查 [opportunity.py](../../pa_engine/price_action/opportunity.py)、[qualified.py](../../pa_engine/price_action/qualified.py)、[test_opportunity.py](test_opportunity.py) 与 [test_qualified.py](test_qualified.py)，沿调用链查看实际管理与执行函数。仅新增本报告与 [test_qualified_review.py](test_qualified_review.py)。未修改任何生产文件、冻结回测或原测试。没有调用秘密、live、network 或 pytest。

qualified 为独立的新研究 variant。未知空间拒绝是明确的保守研究 policy。当前没有真实数据收益验证，本审查的手工收益值不构成策略有效或盈利证据。

## 已复现并由主代理修复的问题

以下两项先在未修复版本复现，再发给 lead。lead 作为新 variant 的生产 owner 修复，本审查代理未编辑生产文件。已移除 expectedFailure，重新实际运行 11 项 review 测试全部通过。

### 价格 bool 校验缺失

修复前的 [opportunity.py](../../pa_engine/price_action/opportunity.py) 通过 float 转换和 isfinite 校验价格，曾接受 True 作为 1.0。将正常候选 stop 设为 True 后 audit 当时未抛异常。新增 test_review_bug_bool_price_must_be_rejected 固化反例，修复后对 entry/stop/target 的 Python bool 和 numpy.bool_ 矩阵全部通过。该历史行为曾与执行层 management price 明确拒绝 bool 的标准不一致。正常 prepare 会生成数值价格，因此此处属于直接 audit API 输入验证问题。

OpportunityConfig 对 Python bool 与 numpy.bool_ 拒绝正常，信号 bar/side 的 bool 拒绝正常。正负无穷的 entry/stop/target 被拒绝。bar/side 无穷在 int 转换处抛 OverflowError，未统一成 ValueError，但没有放行。

### 嵌套 evidence 共享输入引用

修复前的 [qualified.py](../../pa_engine/price_action/qualified.py) 使用 DataFrame.copy(deep=True)，该方法不递归复制 object 单元格。dict(q.evidence) 也只复制第一层。当时运行后修改输入 annotations.signals 第一条 evidence.nested.marker，返回 signals 中的 marker 会同步从 [7] 变为 [7, 8]。新增 test_review_bug_returned_nested_evidence_independent_of_input 复现。lead 对新 variant 的输入 evidence 逐单元格 deepcopy 后，该回归通过。lead 同时复制 context_evidence 与 journal evidence，audit 的 source_event_ids 也独立复制。

审查同时验证正常运行不会主动修改原始输入，且前后重复 execute_reconstructed 的非空 trades/signals 完全一致。这里的问题是返回之后的修改独立性。原实现的 journal、states、features 沿现有 PAResult 引用约定返回，未承诺完整深度快照。lead 本轮已对 journal 的 evidence 作独立复制。本轮 evidence 独立性缺陷已由 lead 在新 variant 修复，此审查代理未改生产。features/states 的完整快照语义未扩展验证。

## 真实非空执行证据

新测试只 mock prepare_reconstructed 返回手工 features、annotations、context、structure。audit_opportunities、build_management_plan、execute_reconstructed、execute_managed、execute 均真实执行。没有 mock execute 或构造假的 PAResult。

- 正常场景保留 2 条候选，只有 trade_eligible=True 的第二次候选提交。产生 1 笔真实 closed trade，entry_bar=2，原第一尝试候选仍保留且没有机会审计证据。
- 跳空场景 bid open=13.0、spread=0.1，成交价为 13.1。相对 stop=9.0 的实际距离为 4.1，大于计划 initial_risk=1.7，仍然 filled。数量与无跳空场景完全相同，没有 EX.FILL_RISK_OR_TARGET 事后拒绝。
- 已知近障碍 11.0 的真实 pipeline 拒绝，reason 为 OPPORTUNITY.INSUFFICIENT_NET_REWARD_RISK，trade_eligible=False，保留原候选及 journal。
- 未知障碍单独验证 KNOWN_OBSTACLE_UNAVAILABLE 和 reject_before_submission，无成交。此全拒绝样本仅证明 policy，没有用作有效性证据。
- signal close 上给出 protected_structure_break 后，真实 plan 使该候选以 PREMISE_ALREADY_FAILED 拒绝。
- 交易和信号均保存 opportunity_audit，记录 source_event_ids=(42,)、available_bar=1、first_active_bar=2。首次成交在下一根。原 journal 保留。

## 语义检查

- 目标选择在 bid 坐标中取方向上较近的 remote target 与已知 obstacle。原测试覆盖 obstacle 较近，新测试覆盖 remote target 较近并镜像多空。
- 成本包含 bid/ask、双侧滑点、双侧佣金。手工多空镜像 planned_unit_risk=1.76，planned_unit_reward=1.24，双方一致。
- audit 只使用候选当前行 plan 与向后 rolling 平均幅度。原测试修改未来管理行和报价不改过去 audit。新增非空成交 prefix 与未来后缀 OHLC 放大 3 倍后，过去已平仓 trade 与 signals 完全一致。
- managed 执行强制 resting_stop。qualified 的 admission 决定发生在 signal close，未加入 trigger bar oracle reject。
- signal-close obstacle 用于准入审计。执行仍调用既有 managed 执行器，远目标和后续收盘管理保持原规则。本次没有将准入参考目标重写为 fill-bar 的已挂目标。
- run_qualified 将机会拒绝候选的 trade_eligible 置 False，journal 仍保留原候选事件中的 E19 尝试资格。journal 是原始事件记录，不能把它的 trade_eligible 视为最终机会准入结果。应使用 signals.evidence.opportunity_audit 和 status_reason。当前未新增单独 opportunity_eligible 列。
- 新 variant 不修改 run_reconstructed；非空基线前后结果一致。本审查没有重新认证全部冻结历史结果，也没有做真实行情回测。

## 运行结果

使用 bundled Python，以 -I -B 直接执行独立 unittest 脚本。系统 python 命令不可用，改用现有 bundled interpreter，未安装依赖。

| 脚本 | 结果 |
| --- | --- |
| [test_opportunity.py](test_opportunity.py) | 6 tests，全部通过 |
| [test_qualified.py](test_qualified.py) | 5 tests，全部通过 |
| [test_qualified_review.py](test_qualified_review.py) | 11 tests，全部通过，无 expectedFailure |

修复后总计 22 tests 全部通过，无 expectedFailure。review 用时约 0.27 秒，原 opportunity 约 0.03 秒，原 qualified 约 1.67 秒。没有真实数据收益验证。
