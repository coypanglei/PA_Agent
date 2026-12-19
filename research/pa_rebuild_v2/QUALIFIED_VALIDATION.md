# Qualified 冻结机会资格回顾性验证

## 范围

真实 XAUUSD M15 共421701根。train 截止2020年，validation 为2021至2023年，test 从2024年起。历史已有多次审阅，所有分段为回顾性标签，未做阈值扫描或按test选择。连续持仓跨界，按 exit_time 归属。

三项主要分支为 context managed 基线、qualified 基础费用、qualified 双倍费用。另以初始资金10000、每笔当前权益1%风险运行两个 qualified 复利补充。固定风险100的主要分支初始资金十亿。默认 OpportunityConfig 固定 .5R、1 average bar、20根。未知障碍拒绝。双倍费用在资格审核和成交执行两处均重新计算。

成本沿用旧冻结假设，spread原始points乘0.01后以0.20价格地板补足，单边滑点训练段ATR中位数2%，即0.029318859692205983，双倍分支两者同时乘2。420598/421701根spread缺失或为零。未计佣金、隔夜费、保证金和逐tick路径。费用和仓位单位为研究模型。

## 全量结果

| case | 笔数 | 总R | PF | 闭合交易DD R | 终值 | 闭合权益DD |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 10482 | -265.908748 | 0.8681 | -285.5319 | 999973409.1252 | -0.0029% |
| qualified | 3573 | -173.752279 | 0.8456 | -188.9039 | 999982624.7721 | -0.0019% |
| qualified2x | 3340 | -280.165878 | 0.7453 | -289.3712 | 999971983.4122 | -0.0029% |
| compound | 3573 | -173.752279 | 0.8456 | -188.9039 | 1582.9041 | -86.1647% |
| compound2x | 3340 | -280.165878 | 0.7453 | -289.3712 | 552.7682 | -94.9233% |

| case | 分段 | 笔数 | 总R | 闭合权益回报 |
|---|---|---:|---:|---:|
| baseline | train | 7099 | -206.576986 | -0.0021% |
| baseline | validation | 1685 | -46.751750 | -0.0005% |
| baseline | test | 1698 | -12.580012 | -0.0001% |
| qualified | train | 2344 | -135.756955 | -0.0014% |
| qualified | validation | 573 | -30.018566 | -0.0003% |
| qualified | test | 656 | -7.976758 | -0.0001% |
| qualified2x | train | 2158 | -215.875563 | -0.0022% |
| qualified2x | validation | 540 | -42.464994 | -0.0004% |
| qualified2x | test | 642 | -21.825321 | -0.0002% |
| compound | train | 2344 | -135.756955 | -75.8223% |
| compound | validation | 573 | -30.018566 | -27.1042% |
| compound | test | 656 | -7.976758 | -10.1875% |
| compound2x | train | 2158 | -215.875563 | -89.0570% |
| compound2x | validation | 540 | -42.464994 | -35.5254% |
| compound2x | test | 642 | -21.825321 | -21.6536% |

## 日历周配对

按UTC周一至下周一将净R归属平仓周。包含零周，首尾partial周单列。只对完整周配对差值执行固定8周 circular moving-block bootstrap，5000次，seed42，95% percentile CI。总差CI为均值CI乘完整周数。调用既有 paired_diagnostics 的纯CSV函数，未重跑旧48块分析。所有比较未做多重检验修正，CI依赖近似平稳和短程依赖假设。

| 分段 | pair | 完整周 | 全覆盖总差R | 完整周总差R | 完整周总差95%CI |
|---|---|---:|---:|---:|---|
| full | qualified-baseline | 925 | 92.1565 | 92.0427 | [19.2762, 167.9023] |
| full | qualified2x-baseline | 925 | -14.2571 | -14.3420 | [-88.3403, 63.9006] |
| full | qualified2x-qualified | 925 | -106.4136 | -106.3847 | [-127.6557, -86.4322] |
| train | qualified-baseline | 615 | 70.8200 | 71.1169 | [5.3020, 137.7204] |
| train | qualified2x-baseline | 615 | -9.2986 | -8.9443 | [-75.0683, 58.1163] |
| train | qualified2x-qualified | 615 | -80.1186 | -80.0612 | [-99.2802, -61.4624] |
| validation | qualified-baseline | 156 | 16.7332 | 16.7332 | [-7.7046, 40.6816] |
| validation | qualified2x-baseline | 156 | 4.2868 | 4.2868 | [-20.2806, 28.3375] |
| validation | qualified2x-qualified | 156 | -12.4464 | -12.4464 | [-18.2791, -5.9946] |
| test | qualified-baseline | 153 | 4.6033 | 4.4894 | [-23.7296, 32.1005] |
| test | qualified2x-baseline | 153 | -9.2453 | -9.3302 | [-37.3935, 18.9740] |
| test | qualified2x-qualified | 153 | -13.8486 | -13.8197 | [-18.4505, -9.5043] |

## 审核、因果与复现

结果目录 [qualified_full](<qualified_full/results.json>) 内含五分支交易、完整候选紧凑表、机会audit、unknown缺失比例及首要拒绝原因、年度汇总、逐笔闭合equity、分段统计、配对逐周序列和源hash。unknown比例以 known_obstacle 真实缺失定义，独立于first-failure reason，避免因优先级掩盖。

正式仅准备一次昂贵 context。明确在研究 prepare_once 中以 try/finally 临时替换 context.annotate_structure 为通过严格等价测试的 structural_fast，之后立即恢复。没有替换 prepare_reconstructed，没有mock正式执行。公开 execute_qualified 接收 prepared observations。状态和事件使用原确认时钟，signal-close观察在下一棒生效。5k真实2024 pilot以未patch原慢public run独立对比fast cache，trades/signals/states/features/journal及summary精确相同。全量fast本次未另跑421k慢oracle，改以当前基线逐交易数值和时间与旧完整CSV精确对齐作为回归证据。

fast与原始结构源码、等价测试和报告的SHA-256已存 source_start/source_end 与 prep_metadata。生产默认仍使用原实现。旧源快照、旧报告和基线CSV各自保存hash且只读。源码起止必须相同才能完成。

闭合交易DD从起始零R高水位计算，closed equity从起始权益高水位计算。两者都不包含未平仓浮亏。R算术和不是资金回报。复利结果由真实每笔1%权益风险执行，daily loss限制沿用执行器默认3%，不能根据固定R求和推算。

不同分支成交集合与退出时点可能变化，因此配对为日历策略路径比较，不能解读成同信号的纯管理因果效果。未知空间拒绝是新增保守研究政策。合成或等价测试不验证视频逐根标注真实性，单市场多次历史审阅无法证明未来盈利。未读取settings、秘密、live或网络，未安装依赖，旧报告和旧结果未改写。

复现先运行[验证器测试](<test_validate_qualified.py>)与独立fast等价测试，再用未存在label运行真实5k pilot，最后只运行一次full。配置和argv见[冻结配置](<qualified_full/frozen_config.json>)。

## 结果解读与候选审核

基础qualified的总亏损较基线少92.156469R，同时成交由10482笔降为3573笔。基线每笔均值-0.025368R，qualified为-0.048629R，双倍费用为-0.083882R。三个主要分支均亏损，qualified的PF也由基线0.8681降为0.8456。总亏损减少伴随交易和风险暴露减少，不能据此宣称每笔期望改善或策略盈利。test段qualified减基线的完整周总差95%CI为[-23.7296,32.1005]R，跨零。full正差区间只描述冻结历史下相对亏损差，未证明未来优势。

| 候选审核项 | 基础费用 | 双倍费用 |
|---|---:|---:|
| 可审核H2候选 | 44208 | 44208 |
| eligible候选 | 11641 | 10748 |
| 拒绝候选 | 32567 | 33460 |
| eligible候选比例 | 26.3323% | 24.3123% |
| 障碍未知 | 13597 | 13597 |
| 障碍未知占可审核候选 | 30.7569% | 30.7569% |
| insufficient_net_reward_risk | 17508 | 18067 |
| known_obstacle_unavailable | 13597 | 13597 |
| obstacle_at_or_before_entry | 1459 | 1793 |
| insufficient_average_bar_space | 3 | 3 |

上述拒绝原因采用首个失败规则。未知障碍比例另外直接由 known_obstacle 缺失计算。实际成交3573/10482的比率含占仓和路径变化，不能视为候选筛选接受率。基础、双倍费用的审核表分别见[基础机会表](<qualified_full/qualified_opportunity.csv>)和[双倍机会表](<qualified_full/qualified2x_opportunity.csv>)。逐年表现见[基线年度](<qualified_full/baseline_year.csv>)、[qualified年度](<qualified_full/qualified_year.csv>)、[双倍年度](<qualified_full/qualified2x_year.csv>)，未据此筛选年份。

复利基础费用全期资金回报-84.1710%，双倍费用-94.4723%。初始十亿的固定风险分支百分比回撤很小是其资金基数设定的结果，不能用来宣传真实账户风险很低。闭合权益逐笔执行值保留在[基础复利曲线](<qualified_full/compound_closed_equity.csv>)与[双倍复利曲线](<qualified_full/compound2x_closed_equity.csv>)。汇总closed equity以起始资金加逐笔net_pnl重建，执行器逐笔equity采用顺序浮点累加，十亿资金基数下二者终值差约1e-5，属于可见浮点累计误差。基线精确对齐直接核对执行器逐笔equity及其它数值列，不使用重建值替代。

## 实际运行证据

唯一full后台任务 bash-b2b0b929e42948aa 已collect，exit code 0，总墙钟约1041.6秒。准备一次110.203秒，baseline执行113.682秒，qualified198.264秒，qualified2x197.913秒，compound198.540秒，compound2x197.506秒。旧context准备1948.362秒，本次实测缩短约17.68倍。这是同数据的有限测量，不保证所有配置的性能或普遍等价。

[完成标记](<qualified_full/complete.json>)确认五case、12个pair/split、source_unchanged和old_inputs_unchanged均通过。[起始源码](<qualified_full/source_start.json>)和[结束源码](<qualified_full/source_end.json>)包含20项SHA-256。[旧输入快照](<qualified_full/old_sources.json>)保留旧源起止快照和旧报告/CSV哈希。[基线精确对齐](<qualified_full/baseline_alignment.json>)确认10482笔全部指定数值列和入出场时间精确相同。未额外进行421701根原慢结构全输出重跑，基线全交易对齐是有限实证。

真实2024年前5000根的最终[pilot证据](<qualified_pilot5000_frozen/pilot_exact.json>)包含原慢与fast的独立prepared全表比对，以及publicrun对cache五表和summary严格比对。最初[pilot失败诊断](<qualified_pilot5000/failure_diagnostic.json>)定位signal_id98、bar330的 signals.evidence.opportunity_audit.known_obstacle，两边都是Python float NaN。原始嵌套dict相等比较将NaN判为不等，递归比较现在只把同类型的双方NaN视作相同缺失，其余值和类型仍严格相等。未跳过evidence或改变生产逻辑。两个后续pilot仅为比较器和prepared独立取证，未修改策略、成本或参数。

验证器七项测试PASS，另public/cache因果资格六项测试PASS。测试证明非NaN浮点微差和Python类型差仍失败。结构优化的独立等价范围见[原fast证据](<../../STRUCTURAL_FAST.md>)。本次所有资格阈值始终固定，未扫参或按test选结果。

在真实repo根使用既有bundled Python运行下列命令。label必须尚不存在，正式full不会覆盖现有结果。

~~~bash
C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe -B -I -m unittest discover -s research/pa_rebuild_v2 -p test_validate_qualified.py -v
C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe -B -I research/pa_rebuild_v2/validate_qualified.py --rows 5000 --start 2024-01-01 --label pilot5000_frozen --fast-prep --pilot-check
C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe -B -I research/pa_rebuild_v2/validate_qualified.py --label full --fast-prep
~~~

