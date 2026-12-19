# 多尺度背景与结构管理集成验证

## 范围与研究假设

本次新实现把多尺度背景、原片 E19 逐次尝试候选、候选资格和共享执行器串接起来。它是可运行的回顾性研究集成，不能宣称完整 PA 系统或已验证盈利。

生产入口为 [reconstructed.py](<../../pa_engine/price_action/reconstructed.py>) 的 `run_reconstructed(frame, ReconstructedConfig) -> PAResult`。外层 pa_config 是特征、入场与执行的唯一配置来源。嵌套 entry_config.pa_config 与 management_config.pa_config 明确由外层覆盖，managed 布尔控制 fixed/managed 分支。

新增假设包括快慢尺度 ATR 方向变化 pivot、慢结构保护与连续接受阈值、回调深度和持续根数划分宽窄通道、ATR 结构缓冲、强棒阈值以及远端 10R 目标。它们是量化研究选择，未声称来自课程的精确数值。MTR 只观察，不生成入场交易，已有仓位可依据结构模块的反向证据退出。

背景观察与候选在当前棒收盘可用，挂单次棒生效。管理指令同样在下根生效。候选计数沿用原片适配器的严格相邻高低突破规则，阴线可以构成多头候选。所有次数候选均保留，非第二次候选标记 RECONSTRUCTED.NOT_SECOND_ATTEMPT，H2 缺 ATR 或有效结构风险标记 RECONSTRUCTED.STRUCTURE_OR_ATR_UNAVAILABLE，执行拒绝理由继续保留。

## 公平比较与成本

四个预先冻结的比较分支为 EMA 原片背景 fixed、多尺度 context fixed、多尺度 context managed、多尺度 context managed 双倍费用。全部采用相同远端 10R 目标、40 根最长持仓、共享下一根执行模型与固定现金风险100，起始资金十亿以避免资金不足截断。EMA 分支指现有 E19 适配器的 sticky EMA 背景，并非更早三 setup 原型。原片旧 2R 历史结果只作参考，不与本次 10R 结果混作管理消融。

固定和管理分支复用同一批 context 候选。管理改变平仓时点后，占仓限制可能改变后续实际成交集合，因此这是同候选的策略路径比较，不能解释为逐笔配对的纯退出收益差。

黄金数据的 ts 是 UTC 毫秒，spread 是 points，先乘规格 point=0.01 转价格单位。报价最小 tick 为0.01。点差地板为0.20，单边滑点为训练段 ATR 中位数的2%，固定为0.029318859692205983。双倍分支同时把点差和滑点乘2。历史点差缺失281155根、零值139443根，两者合计420598/421701约99.74%，绝大多数成本由0.20地板替代，双倍为0.40。费用为研究假设，不能称实测历史点差或真实成交成本，未计佣金、隔夜费、保证金及逐 tick 路径。

训练截止2020年，验证为2021至2023年，测试从2024年开始。全部历史已有审阅，属于回顾性切分，未按测试表现调整参数。跨界持仓按平仓时点归属统计区间，连续执行不在分段边界强行重置。

## 因果测试与运行控制

[集成测试](<test_reconstructed.py>) 六项通过，最终 -I 运行耗时3.712秒。覆盖非空真实候选、非空 H2、修改未来 suffix 不影响过去候选和背景、截断 prefix 一致、全部候选保留、人工非空可成交指令前缀、慢结构事件与直接 annotate_structure(frame, context_config.slow) 完全一致、唯一配置来源和无交易理由。平价零波动样本没有交易的明确原因为 NO_VALID_SECOND_ATTEMPT，不能把空信号下的一致性测试当作有效因果证据。

慢结构只在 build_context 内算一次，同次已计算 slow_events 被组装为对齐的最小事件表传给管理，避免第三次扫描，原事件确认时钟不变。研究脚本缓存同一 context/候选供 fixed、managed、双倍费用复用，成本变动只更新 features.spread 和执行滑点。无 DataFrame attrs 大对象缓存。

2024年前5000根集成先运行成功。EMA 准备0.743秒，context准备2.135秒，管理执行约1.17秒。四分支均有成交，分别97、77、97、97笔。小样本产物保留在 [pilot输出](<reconstructed_pilot5000/results.json>)，其起止源码哈希一致。后续仅补充生产配置来源说明文档字符串，再冻结正式运行。

## 复现命令

在真实 git 根运行现有 Python 环境，先执行测试，再为新实验选择未存在的 label，脚本拒绝覆盖已有输出。

```bash
python -I -m unittest discover -s research/pa_rebuild_v2 -p test_reconstructed.py -v
python research/pa_rebuild_v2/validate_reconstructed.py --rows 5000 --start 2024-01-01 --label new_pilot
python research/pa_rebuild_v2/validate_reconstructed.py --label new_full
```

正式验证未重跑或改写旧执行结果。每个新目录内含 frozen_config、行情规格哈希、全部生产依赖 source_start/source_end、四分支交易和紧凑候选表、年度 setup 汇总、状态与事件计数及各段周 bootstrap。候选 CSV 为控制体积省略重复 evidence 字典，生产 PAResult 和交易记录仍携带证据。

## 正式全量结果

正式任务已完整收集，exit code 0。421701根黄金M15，覆盖2009-03-15 21:00至2026-12-10 08:15 UTC。14项源码起止SHA-256全部一致，见 [source_start](<reconstructed_full/source_start.json>) 与 [source_end](<reconstructed_full/source_end.json>)。未因亏损调整规则或重跑挑选结果。

| 分支 | 全部交易数 | 全样本总R | 训练总R | 验证总R | 测试总R | PF | 闭合交易最大回撤R |
|---|---:|---:|---:|---:|---:|---:|---:|
| EMA fixed | 8728 | +130.86 | -6.80 | +55.36 | +82.29 | 1.0369 | -80.46 |
| context fixed | 7522 | -19.51 | -0.77 | -2.93 | -15.81 | 0.9904 | -82.46 |
| context managed | 10482 | -265.91 | -206.58 | -46.75 | -12.58 | 0.8681 | -285.53 |
| context managed 双倍费用 | 10482 | -513.03 | -400.16 | -81.73 | -31.14 | 0.7549 | -527.17 |

[完整分段统计](<reconstructed_full/results.json>) 和 [CSV](<reconstructed_full/results.csv>) 保留每段笔数、均值、胜率、PF和周区间。全样本927个日历周，四分支周均值95%重抽样区间分别约[-0.0833,+0.3636]、[-0.1642,+0.1212]、[-0.4103,-0.1699]、[-0.6726,-0.4418] R/周。最近测试段 managed 与双倍费用区间均跨零，不能把某近年子段解释为稳健优势。

在当前冻结假设下，多尺度背景没有改善整体收益，管理分支明显亏损且双倍费用更差。EMA固定分支全样本略正且周区间跨零，不能据此宣称完整PA有效或稳定盈利。本轮未进行复利实验，也不以固定风险结果推断复利结果。

EMA产生194703个所有次数候选，context产生173597个，其中有效H2提交44208个。context逐棒阶段分布为宽通道283544、窄通道49543、区间46504、过渡33798、突破8312。该分布高度偏宽通道，是真实输出的模型行为，未用测试结果调阈值修饰。

正式任务总耗时约2317.2秒。EMA准备67.456秒、执行28.562秒。context准备1948.362秒，约32.47分钟，context fixed执行33.071秒，managed执行113.951秒，双倍费用执行113.828秒。观测到工作集约1.41GiB且CPU持续推进。相对5k样本，context准备明显非线性，底层结构模块历史pivots列表扫描有潜在二次复杂度。当前没有在运行中修改算法，后续优化须另做结果等价验证。

## 既有交易记录诊断

仅聚合已完成CSV，未重跑交易或调参。[诊断汇总](<reconstructed_full/reconstructed_diagnostics.json>)、[描述性配对](<reconstructed_full/reconstructed_matched_signals.csv>) 以及 [聚合脚本](<reconstructed_diagnostics.py>) 保留细节。聚合脚本在正式运行后新增，因此不属于正式源码起止清单，它只读既有冻结结果，所有输出属于新 reconstructed_*。

固定和管理实际成交共同signal_id为6085个，固定独有1437个，管理独有4397个。共同集合固定合计-59.73R，管理-182.04R，描述性差-122.31R。固定独有+40.22R，管理独有-83.87R。管理更早退出改变了后续占仓约束，两条路径实际交易数差2960笔，不能把总收益差全归因于对同一笔仓位的退出改善或恶化。

| managed退出原因 | 笔数 | 总R | 每笔平均R |
|---|---:|---:|---:|
| target | 3752 | +1076.49 | +0.2869 |
| stop | 1366 | -1169.40 | -0.8561 |
| stop_gap | 22 | -30.76 | -1.3980 |
| fill_bar_stop | 48 | -48.01 | -1.0002 |
| max_holding | 3582 | -47.95 | -0.0134 |
| management_stop_already_crossed | 1707 | -44.53 | -0.0261 |
| protected_structure_break | 4 | -1.72 | -0.4302 |
| end_of_data | 1 | -0.03 | -0.0303 |

这里 target 包含管理后已知障碍的缩近限价，不能理解为3752笔都达到10R。管理止损已被价格越过时按下根开盘退出，保留此策略边界的独立原因。上述分类只描述结果，不能直接证明哪条规则应删除或修改。

managed多头5600笔-79.14R，空头4882笔-186.77R。入场背景宽通道10058笔-269.02R，窄通道424笔+3.11R。按平仓年看仅2016、2020、2025、2026净R为正，其余年度为负。宽通道比例、两侧与年度表现均为事后描述，没有据此筛掉亏损分组。完整年度计数、总和、均值见 [年度诊断](<reconstructed_full/reconstructed_context_managed_year.csv>)，分组诊断中的入场背景来自signal_id与完整候选表的一对一关联。

## 审计与限制

[验证脚本](<validate_reconstructed.py>)只读取离线历史行情和品种规格 JSON，未读取 settings、秘密、live 接口、网络，未安装依赖。独立运行使用既有 numpy、pandas、parquet 依赖，兼容加载现有 _pydeps。生产模块仅使用标准库、numpy/pandas 与相对导入。

源码起止清单包含所有导入的新旧生产文件，包括包初始化、config/types/features/strategy/execution/structural/context/video_entries/managed_execution/reconstructed，以及验证脚本和集成测试。行情与规格另记 SHA-256。旧报告和旧实验输出没有被覆盖。

周 bootstrap 使用完整 UTC 日历周，包括市场关闭、数据缺口及首尾残周所落入的日历周，零收益周全部保留，固定种子42和3000次重抽样。重抽样把周视为独立同分布，区间不是时间依赖稳健的置信区间。四个分支分别估计自身周均值区间，没有对分支收益差执行配对 bootstrap，不能根据各自区间宣布管理显著优于固定。各期持仓、挂单与结构连续跨界，按平仓时点分段，未进行各期独立重启，不能称严格隔离测试。周数据相关性、同一市场样本、费用假设与多个回顾性比较都限制统计解释。闭合交易回撤未包含持仓内浮动亏损。合成测试不证明真实视频逐根标注精度，尚未完成真实原图量化盲标或未来新增行情的前向验证。
