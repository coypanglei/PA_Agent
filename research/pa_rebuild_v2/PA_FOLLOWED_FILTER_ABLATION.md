# 新增突破跟随后收回候选与过滤器消融

## 范围与当前结论

原v064 Engine/SimBroker与M1，点差主口径0.1、原账户日损/总风险/并发、时段、止损几何、TP1/runner、追踪与重入保留。新候选在原failed_breakout输出之后追加，经原scan的regime/always-in准入和可选六过滤器。

新增候选当前有历史收益提升，前后两段与0.2压力的总R方向一致。但边界来自收回时当前可见zone回看历史，合并与ATR宽度可能变化，尚未通过突破起点冻结边界的验证，不能宣称完整PA语义、未见行情盈利或上线结论。

## 候选与六过滤器四组对照

|模式|过滤器数|成交|总R|现金模拟净利|平仓回撤%|
|---|---:|---:|---:|---:|---:|
|original_with_six|6|1051|254.827752|34929.34|3.95|
|new_with_six|6|1223|284.469650|45789.98|4.29|
|original_without_six|0|9606|-109.724013|-3197.35|97.79|
|new_without_six|0|11139|-78.622148|-3095.94|97.36|

## 逐条移除过滤器

每臂只从传给原Engine的过滤器列表中移除一个回调。RegimeSwitch.__call__直接通过；ATR和H1门内部有独立RegimeSwitch实例，所以移除该回调没有关闭内部牛市逻辑，不能称完整关闭状态切换。DowntrendWideLongFilter移除同时改变拒单与宽止损处理，属于规则组消融。

|移除回调|候选|成交|总R|现金模拟净利|平仓回撤%|
|---|---|---:|---:|---:|---:|
|DowntrendWideLongFilter|original|1853|271.771109|33892.70|25.77|
|VarianceRatioFilter|original|1759|261.101853|34640.69|12.01|
|PaRangeTradeGate|original|1224|249.754154|32504.47|5.48|
|AtrFloorGate|original|1758|194.036847|22856.50|34.05|
|RegimeSwitch|original|1051|254.827752|34929.34|3.95|
|H1AlignGate|original|1895|224.323082|23689.75|6.28|
|DowntrendWideLongFilter|new|2192|308.655115|52235.98|31.32|
|VarianceRatioFilter|new|2026|292.526506|45009.45|12.05|
|PaRangeTradeGate|new|1407|282.585844|43784.43|5.32|
|AtrFloorGate|new|2035|197.940288|22961.88|44.13|
|RegimeSwitch|new|1223|284.469650|45789.98|4.29|
|H1AlignGate|new|2176|256.803301|32517.22|6.17|

## 保留六过滤器的固定规则复验

|范围|候选|成交|总R|现金模拟净利|平仓回撤%|
|---|---|---:|---:|---:|---:|
|followed_candidates_full|baseline|1051|254.827752|34929.34|3.95|
|followed_candidates_full|add_followed_reclaim|1223|284.469650|45789.98|4.29|
|followed_candidates_early|baseline|361|68.878419|2986.25|4.64|
|followed_candidates_early|add_followed_reclaim|422|80.313205|3868.19|5.13|
|followed_candidates_late|baseline|688|184.020617|17049.56|3.76|
|followed_candidates_late|add_followed_reclaim|798|201.465710|20116.88|4.06|
|followed_candidates_stress|baseline|1077|228.679211|29271.52|4.08|
|followed_candidates_stress|add_followed_reclaim|1254|252.266912|37491.99|4.12|

## 逐笔与覆盖

新增定义记录5350条可构造Signal候选；取消收回棒颜色限制为5352条，最终两臂成交相同。另有665条被旧make_signal止损几何拒绝。候选账本位于六链前，不能将其条数当挂单数。

{"common": 1014, "removed": 37, "added": 209, "removed_r": 10.007724983808275, "added_r": 38.87122386481741, "common_r_delta": 0.7783992545594156}

现有五项候选契约测试覆盖连续三阶段、单次外侧不足、旧事件隔离、边界出生及初始内侧条件。原候选在扫描输出层保留，账户并发/资金路径仍会改变后续交易，不能用新增交易直接加回基线推演。

## 局限与下一步

本次只关闭六条策略过滤器回调，仍保留setup原生regime/side/always-in、止损和账户风险；不是完全无约束价格形态。现金模块按实际sim_lots整笔平仓汇总，缺少完整持仓浮亏和融资费。原当前M15 ATR追踪问题沿用旧口径。所有历史反复查看，尚无盲测。

审查中的首根外侧close却不越影线疑点，在合法OHLC下不成立；真正未解决的是用当前合并zone几何回溯历史episode。下一步固定突破前已知边界，保持其价格与身份到收回或8棒失效。收益阈值不按本结果调参。
