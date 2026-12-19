# 共同执行比较的独立审查

## 当前结论

已完成适配器、旧候选账本与真实执行器的小样本独立检查。已只读审查新比较 driver，并以非空回归验证 owner 修复。已完成 retry1 实际 5000-bar 运行输出的轻量独立核验，候选、成交、窗口及哈希证据通过本轮研究口径审查。没有运行重复 pilot，没有访问 settings、live 或网络，没有使用 pytest。仅新增本文及 [独立 unittest](<test_common_comparison_review.py>)，生产代码和 owner 文件均未修改。

## 已验证的证据

使用隔离 Python `-I research/pa_rebuild_v2/test_common_comparison_review.py` 运行 15 项 unittest，全部通过。最后一项只读既有产物，不运行 pilot。没有 skip 或 expectedFailure。运行环境由 bundled Python 提供，pandas 为 3.0.1。

- [旧账本](<common_candidates_pilot_ledger.jsonl>)有 825 行，pass 为 17。施加 session、event 与 duplicate 条件后有 260 行。共同 raw 执行组不能直接复用未施加这些条件的 825 行。原始 825 行仍应完整保留在审计 ledger。
- 每一行 before、after 的 entry 和 stop 经 Decimal 检查均位于 0.01 tick 网格。全部 signal_id 为唯一整数且小于 2 的 52 次方，标准 JSON 往返无损。全部 ISO UTC bar OPEN 加 900000ms 等于 available_close 与 before.ts。
- [make_signal](<../../pa_engine/setups/base.py#L49-L59>) 与 [DowntrendWide](<../../pa_engine/setups/downtrend_wide.py#L68-L75>)显式按 tick 取整后 round 到小数十位。结合当前 825 行实际网格检查，本次旧 entry/stop 的 JSON 默认十位小数精度没有造成可见几何损失。此结论不覆盖任意 meta 浮点的逐位精度，也不替代 source hash。
- 非空人工 scanner 验证 raw 使用 before，filtered 使用 after，filter 深拷贝没有污染来源对象。提取互斥状态与候选唯一 ID 守恒，limit 保持 unsupported。
- 非空 prefix 保持原始 expiry 时间、几何、ID、filter 快照与提取状态。expiry_bar 随窗口截断属于预期差异。周末缺口严格执行 OPEN 小于 expires_ts。
- 实际调用共同 execute，验证信号根触价不能当根成交、次根 gap 成交价包含 .20 spread 与 .0293189 slip、short stop 只加一次 spread、成交后仍 open 计为 filled。
- 实际执行覆盖 expired、cancelled、filled、ignored、rejected 与期末 pending，候选行没有重复。filled 等于 closed trades 加期末 open，nonfilled 为补集，不与明细状态再次相加。
- 非空执行 prefix 与空仓 evaluation 起点用例通过，start_bar 以前没有订单或成交。session 使用收盘时间与指定 offset，窗口下标遵守左闭右开。
- pandas DatetimeIndex 的 s、ms、us、ns 四种底层分辨率与非 UTC 输入均通过明确 UTC-ms 正规化检查。
- Driver 非空对称用例将同一 close-time mask 同时送入 prepare_legacy 与 prepare_h2，raw、filtered 与 H2 均只提交相同两根信号。非空 event 配置显式拒绝，没有单侧静默忽略。

## Driver 审查与修复

[比较 driver](<run_common_comparison.py>)已确认从完整 prehistory 截至 END 构建特征及 prospective H2，执行阶段仅使用 [BEGIN, END) 的 5000 根并从空仓开始。三组共用 session 收盘 gate，当前版本 event 列表为空且显式拒绝非空配置。raw 取 before，filtered 取 after，source expiry 与 final window clip 明示，H2 保留全部候选与 selection 状态。共同执行使用 fixed risk 100、fixed 10R、max holding 40 bars、slip 0.029318859692205983、spread .20 floor、close_at_end=True 与 fixed exits。

审查发现非空成交汇总曾使用不存在的 pnl 列，owner 已统一改为 net_pnl。另一处 prefix 会将仍有效挂单在 cut-1 人工 expired。独立回归先复现 expired 与未来 filled 的冲突，owner 随后加入 clip_expiry 参数，prefix 明确关闭该截断。修复后测试要求 cut=4 的订单仍 pending、未来 bar=6 成交，13 项全部通过，没有弱化断言。

Driver 对全部 pa_engine Python 源码、adapter、driver/unit、旧 summary/ledger/signals、行情 parquet 与版本参数 JSON 记录 before/after hash，并冻结完整 Params.model_dump 与执行配置。pydantic 默认值代码在 pa_engine/config.py 中，已在 hash 集合。旧 summary 自身仅有部分代码 hash，不能自动证明历史提取时的行情及 ledger 来源完整性。当前新增 hash 证明此次读入的精确输入及运行期间稳定性。

Driver 自主选择 initial_equity=1e9，使 3% UTC 日亏损阈值为 3000 万，与每单 100 现金风险相比基本不构成约束。这是共同候选消融的研究配置，应随结果披露。它不能代表旧生产账户风控。

## 实际输出独立核验结果

核验采用已完成的 [retry1 summary](<common_comparison_pilot_20261218_retry1_summary.json>)、[冻结输入](<common_comparison_pilot_20261218_retry1_freeze.json>)、[共同 frame](<common_comparison_pilot_20261218_retry1_shared_frame.csv>)、[旧完整 ledger](<common_comparison_pilot_20261218_retry1_legacy_ledger.jsonl>)、[H2 完整 ledger](<common_comparison_pilot_20261218_retry1_h2_ledger.jsonl>)及三组成交和信号产物，没有重跑 pilot。

| 研究组 | 提交候选 | filled / closed | nonfilled | sum R |
| --- | --- | --- | --- | --- |
| legacy raw | 260 | 63 | 197 | -23.9711787171 |
| legacy filtered | 17 | 8 | 9 | +9.6581630728 |
| H2 EMA | 146 | 48 | 98 | -8.9679400527 |

- 直接从三组 JSONL 重算互斥 status 计数与 sum R，和 summary 一致。filled ID 集合与 trades ID 集合一一相等，没有重复、丢失或 prehistory trades。期末三组均无 open position 或 pending order。
- 共同 frame 恰有 5000 行，global_bar 连续为 352015 至 357014。全部提交信号位于共同 eligible mask，expiry 不越过 END，全部成交 fill_bar 严格大于 signal bar。
- 完整旧 ledger 825 行、common raw 260、filtered 17 均守恒。H2 ledger 2239 行，1771 non_h2、322 session、146 submitted，和 selection 汇总一致。
- freeze 与 summary 的输入 hash 集合完全一致，全部 source before/after 相等。独立重新计算行情 parquet、版本 JSON、pydantic 参数默认值代码、旧三项输入及 driver 的当前 hash，并与记录匹配。共同 frame 的实际 sha256 与 summary 一致。未重新散列全部无关模块，全部源码前后稳定性采用 owner 留存的两份完整 hash 集合作相等检查。
- cut=354515 的三个 prefix 检查均 equal，分别比较 139/12/70 个非 pending 信号和 30/5/23 笔已平仓交易。旧 raw 此时有 open position，检查并非空集合通过。H2 全 prehistory 候选 prefix equality 亦记录通过。

旧 filtered 只有 8 笔成交，本次正收益不足以证明策略优势。三组结果仅描述共同执行政策下的这个回顾性短窗口。

研究范围仅为主 setup 消融。旧生产多仓、账户状态与 limit 重入不在本实验范围内，不把 limit 改写成 stop，不从 trades 反推候选，不宣称生产 replica 或独立 holdout。
