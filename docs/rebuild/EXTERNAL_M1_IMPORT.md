# 获取更早样本：外部 M1 数据导入

## 为什么需要

当前 MT5 导出的 XAUUSD M1 从 **2021-01-01** 开始，只有 5.9 年。
更早的 M15 数据（2012-2020）**每天只有 1 根 K 线**，是日线伪装的，不能用于 M15 策略。

因此回测样本被限制在 2021 年后，而策略在 2021-2023 大部分时间休眠，
**真正有效的交易期只有 2024-2026 约 3 年**——这就是需要补历史数据的原因。

## 数据源

| 来源 | 覆盖 | 粒度 | 格式 | 备注 |
|---|---|---|---|---|
| **HistData.com** | 2009 起 | M1 | CSV（分号，NY 时间） | 免费，推荐 |
| **Dukascopy** | 2003 起 | Tick/M1 | CSV / bi5 | 免费，机构级报价 |
| Yahoo GC=F | 2000 起 | 日线/分钟 | 期货非现货 | 有基差，需对账 |

## 工具

`tools/eng_import_external_m1.py` — 自动识别 4 种格式：

1. HistData 原始：`01.02.2009 00:00;0929.90;0931.90;0927.90;0928.60;0`
2. HistData GMT：`2009.02.01,00:00,0929.90,931.90,927.90,928.60,0`
3. Dukascopy ISO：`2009-02-01T00:00:00Z,929.90,931.90,927.90,928.60,0`
4. 已归一化（带表头 datetime_utc,open,high,low,close,volume）

### 用法

```bash
# 1. 先 dry-run（不写文件）
python tools/eng_import_external_m1.py --files XAUUSD_2009.csv --dry-run

# 2. 正式导入（默认合并到现有 M1）
python tools/eng_import_external_m1.py --files XAUUSD_2009.csv XAUUSD_2010.csv

# 3. 若时间戳已是 UTC
python tools/eng_import_external_m1.py --files ... --histdata-local=UTC
```

### 自动对账（必看）

如果与现有数据有时间重叠，工具会比对 OHLC：

```
overlap close: median diff 0.0000, p99 0.0000
```

差异 > 1.00 会打印 `WARNING: overlap differs by more than 1.00 -- check the timezone flag`。
**不同数据源的黄金报价有 1-5 美元基差，衔接处出现大跳空会让回测产生假信号。**

## 导入后步骤

```bash
python tools/eng_rebuild_m15_from_m1.py   # 从 M1 重采样 M15
python tools/eng_fetch_history.py --tf M15  # 检查数据质量
python tools/eng_backtest.py --params v048 --period 2009-01-01..2026-12-10 --equity 3975
```

**注意**：`eng_rebuild_m15_from_m1.py` 会用 M1 重采样覆盖 M15，
所以 M15 会变成 2009 起，之前所有回测结果都会变化，需要重新验证。

## 预期收益

**样本从 5.9 年 → 17 年（2009-2026），约 3 倍。**

能回答当前无解的问题：
1. 策略在 2011-2015 熊市（金价 1900→1050）表现如何？
2. `downtrend_wide` 熊市过滤在更长样本上是否仍有效？
3. 2024-2026 的 +263% 是常态还是特例？
4. 参数是否真稳健，还是只在 2021-2026 有效？

## 风险

1. **数据源差异**：HistData 是零售经纪商聚合报价，和你 MT5 经纪商可能有 1-5 美元基差
2. **点差缺失**：外部数据无点差，回测用固定 `default_spread=0.2`
3. **早期数据质量**：2009-2012 黄金流动性远不如现在，滑点假设可能过于乐观
