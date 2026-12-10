# 样本外验证协议（LOCKED 2026-12-06）

## 为什么要锁

v004→v012 全部在同一段 2021-2026 数据上调参，存在过拟合。本文把数据切成互不重叠的三段，并规定：
**只有 holdout 的结果可以用于"是否上线"的决策；validate/holdout 上不得再调参。**

## 切分（config/engine/splits.json）

| 段 | 区间 | 用途 |
|---|---|---|
| train | 2021-01-01 ~ 2023-12-31 | 允许反复调参 |
| validate | 2024-01-01 ~ 2025-12-31 | 只用于选择/对比候选，不据此改结构 |
| holdout | 2026-01-01 ~ 2026-11-25 | **只跑一次，跑完即锁** |

## 诚实声明

- 2026 的结果此前已经多次出现在开发过程中，因此**严格意义上已污染**，本 holdout 不是纯净样本外。
- 唯一真正干净的样本外检验是**从现在起的向前数据**（2026-12 之后）。
- 因此本协议的作用是：①冻结当前候选；②留档 holdout 基准；③此后任何参数改动都不得再碰 holdout，只能靠向前数据验证。

## 冻结候选

`v011a`（v010 + breakout_retest 关闭）。一旦本协议生效，v011a 的参数不再修改。

## 上线判据（预先登记）

向前实盘/demo 至少 8 周，且同时满足：
1. 交易数 ≥ 60；
2. 期望 R > 0；
3. 最大回撤 < 15R；
4. 实际滑点中位数 ≤ 0.05 ATR（否则按成本报告判定失效）。

不满足则回炉，不得通过延长观察期"等它变好"。

## 复核命令

```
python tools/eng_backtest.py --params v011a --period train
python tools/eng_backtest.py --params v011a --period validate
python tools/eng_backtest.py --params v011a --period holdout   # 只跑一次
```
