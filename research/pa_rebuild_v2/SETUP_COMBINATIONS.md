# 原 v064 引擎全部原生 setup 组合比较

## 实验范围

原生注册表为 squeeze_breakout、trend_pullback、range_fade、failed_breakout、breakout_retest，穷举全部 31 个非空启用集合。每次从 v064 重新加载，只改 setup.enabled。原生扫描顺序、regime、always_in、2–3ATR止损、旧六过滤器、时段、TP1/runner、重入、多仓和账户风控沿用原设置。H1/周线名单只对原配置列出的 setup 生效。生产配置未写入。

0.1 是缺失/零点差填充值和价格上限，正点差原始 points×0.01。滑点保留 v064 的 0.02ATR，零佣金。初始资金4000，目标风险1%，复利，原 Engine/SimBroker 与 M1 执行。E19 额外研究适配器不属于这5个原生setup。当前排名未叠加上一轮语义包装。

## 全历史排名（按现金模拟净利降序）

|排名|mask|setup集合|成交|总R|净利|平仓回撤%|
|---:|---:|---|---:|---:|---:|---:|
|1|14|trend_pullback + range_fade + failed_breakout|1066|257.664766|35123.28|4.17|
|2|12|range_fade + failed_breakout|1051|254.827752|34929.34|3.95|
|3|15|squeeze_breakout + trend_pullback + range_fade + failed_breakout|1100|250.049205|34336.29|3.99|
|4|13|squeeze_breakout + range_fade + failed_breakout|1085|247.189866|34246.12|3.91|
|5|28|range_fade + failed_breakout + breakout_retest|1376|234.734663|29240.72|5.81|
|6|30|trend_pullback + range_fade + failed_breakout + breakout_retest|1390|234.605013|28038.87|6.62|
|7|29|squeeze_breakout + range_fade + failed_breakout + breakout_retest|1409|227.200773|27844.11|6.03|
|8|31|squeeze_breakout + trend_pullback + range_fade + failed_breakout + breakout_retest|1424|227.239208|27814.21|6.64|
|9|6|trend_pullback + range_fade|672|168.155143|13492.90|7.58|
|10|4|range_fade|657|165.765078|13275.68|7.47|
|11|7|squeeze_breakout + trend_pullback + range_fade|706|160.276879|13139.39|7.53|
|12|5|squeeze_breakout + range_fade|691|157.740156|12629.55|7.50|
|13|20|range_fade + breakout_retest|989|145.301230|10895.06|14.27|
|14|22|trend_pullback + range_fade + breakout_retest|1004|146.826421|10880.35|15.48|
|15|21|squeeze_breakout + range_fade + breakout_retest|1023|138.124635|10669.53|14.37|
|16|23|squeeze_breakout + trend_pullback + range_fade + breakout_retest|1038|139.391096|10649.50|15.34|
|17|10|trend_pullback + failed_breakout|436|91.599607|5714.64|7.34|
|18|8|failed_breakout|418|86.993062|5233.93|9.38|
|19|9|squeeze_breakout + failed_breakout|453|78.273687|4908.95|9.57|
|20|11|squeeze_breakout + trend_pullback + failed_breakout|468|79.686813|4897.72|9.99|
|21|26|trend_pullback + failed_breakout + breakout_retest|759|70.037849|4091.39|13.01|
|22|24|failed_breakout + breakout_retest|745|68.761152|4005.97|15.68|
|23|25|squeeze_breakout + failed_breakout + breakout_retest|779|59.059802|3763.67|15.68|
|24|27|squeeze_breakout + trend_pullback + failed_breakout + breakout_retest|794|60.344263|3721.46|16.98|
|25|2|trend_pullback|14|0.725054|-16.51|2.41|
|26|1|squeeze_breakout|35|-8.638084|-131.09|4.11|
|27|3|squeeze_breakout + trend_pullback|49|-7.918760|-149.43|4.33|
|28|16|breakout_retest|334|-14.928298|-469.68|15.94|
|29|18|trend_pullback + breakout_retest|348|-14.175058|-481.33|15.80|
|30|17|squeeze_breakout + breakout_retest|369|-23.319110|-563.28|18.37|
|31|19|squeeze_breakout + trend_pullback + breakout_retest|383|-22.694382|-585.62|18.54|

## 主要候选的分段与压力

|mask|早段R/净利/DD%|晚段R/净利/DD%|0.2压力R/净利/DD%|
|---:|---|---|---|
|12|68.8784 / 2986.25 / 4.64|184.0206 / 17049.56 / 3.76|228.6792 / 29271.52 / 4.08|
|13|61.9091 / 2831.12 / 5.61|183.2073 / 17243.35 / 3.73|219.4149 / 28703.02 / 4.14|
|14|71.0365 / 3054.08 / 3.81|184.0812 / 16909.99 / 4.21|231.0558 / 29402.44 / 4.05|
|15|64.1027 / 2918.59 / 4.66|183.1270 / 16895.34 / 4.21|222.1328 / 28703.46 / 4.12|
|31|58.8184 / 2667.44 / 7.11|165.6571 / 14346.48 / 6.14|196.6808 / 22672.83 / 6.44|

两段以2018-01-01 UTC分界，各自重新从4000起始，历史用于预热，不能把分段净利相加当连续复利。早段和晚段各自全部31组合已执行，0.2仅对mask12/13/14/15/31做候选压力复核。

## 样本内领先组合与取舍

现金与总R的全历史第一是 mask 14，比原mask12多 2.837014R，现金多 193.94，回撤从 3.95% 到 4.17%。

现金/平仓回撤的Pareto集合（按已显示的两位小数回撤）为 [2, 12, 13, 14]。小成交数低风险组合可能位于前沿，不能因此称为实用最优。

领先组合相对基线共同1051笔，删除0笔（旧R 0.000000），新增15笔（R 2.875838），共同交易R变化合计-0.038824。存在组合资金和并发路径影响，不能把组合提升解释成单setup的可加贡献。

周配对差平均 0.003064R/周，8周块重采样95%区间 [-0.006284, 0.013632]，3000次、种子42。该区间未校正31组合筛选效应，属于回顾性诊断。

## 逐年表现（基线、全历史第一、全开）

|年|mask12总R|mask14总R|mask31总R|
|---|---:|---:|---:|
|2009|8.2868|7.2616|6.1692|
|2010|-2.5934|-2.5275|-7.9399|
|2011|40.7804|40.7670|37.3573|
|2012|4.3344|4.3344|4.0853|
|2013|-5.3921|-3.0918|1.7960|
|2014|1.5559|1.5559|-0.4443|
|2015|2.7422|2.7422|-0.5118|
|2016|15.2285|16.0590|10.9782|
|2017|3.9357|3.9357|7.3285|
|2018|-3.1007|-3.1007|-5.8131|
|2019|6.9137|6.9170|7.2802|
|2020|18.4470|18.4449|15.3044|
|2021|8.0463|8.0463|8.9207|
|2022|-0.1260|2.1270|2.4911|
|2023|-1.1402|-2.1433|-4.0662|
|2024|-2.9545|-4.9613|-12.6208|
|2025|112.1252|114.7385|112.5149|
|2026|47.7385|46.5599|44.4095|

## 核验和限制

31个全历史、31个早段、31个晚段、5个成本压力组合的逐笔CSV和源哈希全部核验。原mask12的trade_id和逐笔R与既有1051笔基线一致。3项配置测试确认仅启用开关变化、31集合唯一、配置实例隔离。

现金模块读取broker实际sim_lots，但按整笔退出汇总现金和保证金，是平仓序列近似。回撤不含持仓浮亏、融资费和逐tick路径。旧 SimBroker 当前M15 ATR trailing读取问题保持原执行口径，本次未修正。

所有历史都已多次查看。31组合选优有多重筛选偏差，历史第一不能证明未来最优。trend_pullback单项成交稀少，领先组合提升幅度很小且分段现金表现不一致。五项全开在这套冻结参数下未优于基线。

机器文件见 setup_combinations_full_010/summary.json、ranking.csv 及 mask_*_trades.csv，分段目录为setup_combinations_early_010、setup_combinations_late_010，压力目录为setup_combinations_stress_020。
