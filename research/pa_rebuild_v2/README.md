# PA 独立重建研究入口

最终交付请先读[统一交付说明](<DELIVERY.md>)，它区分已经落地的规则代码、真实验证结果和仍未完成的音画与图例核验。

## 当前结论

已交付独立、无LLM的离线研究策略、33集原片字幕证据、逐集审阅和明确差距台账。没有替换运行策略，没有修改旧交易链或调度。最终资格版真实全历史基础3573笔/-173.75R、双倍3340笔/-280.17R，1万/1%复利终值1582.90/552.77，不具备上线依据。完整PA体系、逐段音频核验和全部图例盲标注尚未完成，不能称精确复现全部教学或已验证盈利。

## 建议阅读顺序

先读[PA体系综述](<PA_SYSTEM.md>)理解课程结构，再读[最终资格验证报告](<QUALIFIED_VALIDATION.md>)和[规则差距](<RULE_GAPS.md>)。早期[重建阶段报告](<RECONSTRUCTION_REPORT.md>)与[初版验证报告](<VALIDATION_REPORT.md>)保留当时状态，后续结论以明确版本的独立报告为准，不应把早期“未实现”当作所有新模块仍缺失。

1. [规则与原片差距](<RULE_GAPS.md>)说明哪些是原文、哪些是研究近似和未覆盖。
2. [逐集审阅](<episode_reviews/E01.md>)从第一集开始，所有33集各有同名编号报告，并引用[原片字幕](<video_transcripts/E01.jsonl>)的可定位行。
3. [来源审计](<source_audit.md>)及[原片采样清单](<video_transcripts/manifest.json>)保留33集视频和字幕SHA-256、32125个逐秒OCR样本与质量限制。
4. [独立架构设计](<STRATEGY_DESIGN.md>)分开结构事实、背景、交易机会、执行及管理。
5. [原片二次入场实现规则](<VIDEO_ENTRY_RULES.md>)与[结构观察层规则](<STRUCTURAL_RULES.md>)对应已实现的新模块。
6. [执行审计](<EXECUTION_AUDIT.md>)解释旧基线前视问题、费用数据和本地抽帧过程。
7. [独立代码审查](<CORE_REVIEW.md>)记录反例、修复、测试及剩余语义缺口。

## 资格变体验证

[第三轮冻结验证](<ROUND3_PLAN.md>)已完成，[最终报告](<QUALIFIED_VALIDATION.md>)和[主代理独立复核](<qualified_verification.json>)均确认负结果。采用[严格等价结构快版](<STRUCTURAL_FAST.md>)减少重复计算，并精确复现旧基线全部10482笔数值及时间。离线命令可显式--mode qualified，默认模式不变。

## 原片案例与统计复核

[第二轮进度](<ROUND2_PROGRESS.md>)补充[来源约束案例](<CHART_CASES.md>)、[配对周区块诊断](<PAIRED_DIAGNOSTICS.md>)和[已知回报空间审计](<OPPORTUNITY_AUDIT.md>)。有两项原图对齐仍明确未验证，机会审计只是独立观察器，未接入冻结策略，不代表获得新的收益结论。

## 老策略增量PA优化

本轮短窗最终输出为[legacy_pa_pilot_2024q1_final2](<legacy_pa_pilot_2024q1_final2/summary.json>)，全历史对照见[LEGACY_PA_FULL_HISTORY.md](<LEGACY_PA_FULL_HISTORY.md>)，并含完整逐笔与PA拒绝账本。

[老策略优化协议](<LEGACY_PA_OPTIMIZATION.md>)及[已完成pilot负结果与逐候选理由](<LEGACY_PA_PILOT.md>)以无LLM v064确定性策略为基线，用原完整Engine/SimBroker只附加一条PA背景方向门。5000根短窗中该门筛掉一笔+0.771R赢家，不能称优化成功。成本遵守用户给定0.1点差默认和上限。旧trail的未收盘ATR路径问题和规则—视频差距仍明确披露。

## v064的多类PA思路试验

规则定义与来源/代码差距见[PA_RULE_FAMILIES.md](<PA_RULE_FAMILIES.md>)；全历史实绩以当前矩阵收据为准。

不仅有方向过滤，也分别将已知结构缩短远端目标、成本后空间拒单和阶段风险预算接入原v064完整引擎，五臂全历史逐笔、cash/R、年份及规则决策ledger见[规则家族全历史报告](<LEGACY_PA_RULE_FAMILIES.md>)和[最终冻结收据](<legacy_pa_rule_matrix_final2/summary.json>)。另有[E19第二次入场新setup审计](<E19_NATIVE_LEGACY_TEST.md>)：严格兼容臂全历史仅新增3笔、总R略降；按用户授权保留E19原生止损的原生臂虽新增1112笔原生交易，总R亦下降，均不构成盈利结论。结果没有一个单项能被无条件称为优于v064：目标及空间规则降低总R，phase-risk是降暴露/降回撤而降低现金净利，方向许可抬均R却明显少总收益。均为回顾性研究，不是盲测。

## 后续重建进展

[后续进度](<ROUND1_PROGRESS.md>)记录新增的多尺度背景、确认结构后的退出管理、等值微型缺口及旧笔记时间校准。旧阶段报告保留当时结论，新增行为与正式实验单独记录。离线命令可显式--mode reconstructed或reconstructed-fixed，共用相同远目标作管理消融。所有隔离测试可用[run_checks.py](<run_checks.py>)一次运行，结果写入checks_latest.json。

## 已实现代码

- [video_entries.py](<../../pa_engine/price_action/video_entries.py>)以原片定义记录候选、实际恢复尝试、挂单和成交，计数不依赖棒色。
- [structural.py](<../../pa_engine/price_action/structural.py>)记录确认摆点、保护结构、三棒微型缺口及MTR候选，当前只观察不交易。
- [strategy.py](<../../pa_engine/price_action/strategy.py>)保留初版三setup研究代理，便于对照语义差异。
- [execution.py](<../../pa_engine/price_action/execution.py>)共用次根生效、成本、原始风险分母、结构失效撤单及跳空实际成交模拟。
- [run_strategy.py](<run_strategy.py>)为独立离线命令，不读取应用设置、密钥或连接实盘。

## 离线运行

从仓库根运行，以下黄金价格参数仅为本次研究假设。实际数据单位和费用必须自行匹配，不能照搬到其它品种。

```bash
python -I research/pa_rebuild_v2/run_strategy.py data/history/XAUUSD_M15.parquet research/pa_rebuild_v2/my_run --mode video-entry --tick-size 0.01 --point 0.01 --spread-floor 0.20 --slippage 0.029318859692205983 --bar-minutes 15 --equity 10000 --risk-fraction 0.01 --close-at-end
```

输出目录必须不存在，避免覆盖旧研究。命令导出trades、signals、states、journal和manifest。输入ts按UTC毫秒及棒开盘标签解释，spread按point转换。显式bar duration用于available_close，不从未来索引猜测。原始点差缺失很多，floor是研究假设。缺省不在数据末强平，示例显式请求强平。当前执行模型不含真实保证金、融资费、逐tick撮合或组合风险，不能直接接入真实下单。

## 隔离测试

```bash
python -I pa_engine/price_action/selftest.py
python -I pa_engine/price_action/selftest_structural.py
python -I pa_engine/price_action/selftest_video_entries.py
python -I research/pa_rebuild_v2/test_price_action.py
python -I research/pa_rebuild_v2/test_source_extensions.py
python -I research/pa_rebuild_v2/test_validation.py
python -I research/pa_rebuild_v2/test_run_strategy.py
python -I research/pa_rebuild_v2/check_evidence.py
```

这些独立脚本不加载仓库pytest自动fixture，避免接触真实运行设置。测试通过只证明已测人工路径的实现契约，不证明交易盈利或视频覆盖完整。

## 实验版本解释

同目录保留initial、v2_fixed、v3_final和video_v1等前缀。前缀名称不是质量等级，v3_final运行期间修复了到期收盘清理，原进程仍持有开始时的旧模块，必须按source_start与source_end记录解释。原片版本之后又补充NaT时长与布尔背景类型校验，未改变有效行情的核心规则。不可把不同源版本的结果混称为当前代码逐位复现。最终报告会逐项注明。

历史分割是回顾性训练、验证和测试，所有历史行情都曾被使用，不能称真正盲测。初版和新原片版本同时改变了背景、计数、止损锚点与执行细节，收益差不能归因于单一规则。旧基线另外有ATR前视和成本/时段差异，只作参考。
