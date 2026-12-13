# GitHub EA / 开源策略调研（第二轮）

调研时间：2026-12-13。目标：收集 EA 类和开源策略实现，重点是震荡/区间逻辑。

## 一、找到的项目

| 项目 | 星 | 语言 | 策略 | 价值 |
|---|---|---|---|---|
| [MT5-Automation-Labs/mt5-gold-scalper-ea](https://github.com/MT5-Automation-Labs/mt5-gold-scalper-ea) | **149** | MQL5 | Z-score 均值回归 + Donchian 突破双策略 | **最高** |
| [fatihaziz/GoldTraderEA](https://github.com/fatihaziz/GoldTraderEA) | 1 | MQL5 | 14 种技术混合（形态/波浪/枢轴） | 低（贪多） |
| [presscafe/Golden-Strategist-EA](https://github.com/presscafe/Golden-Strategist-EA) | 0 | MQL5 | 高频 HMA + ATR | 低 |
| [HrudithL/ReTrade](https://github.com/HrudithL/ReTrade) | 0 | Python | Opening Range Breakout（9:30-9:35） | 中（工程规范） |
| [youngboiiii/BB-Gold-Scalper-EA](https://github.com/youngboiiii/BB-Gold-Scalper-EA) | — | MQL5 | 布林带剥头皮 | 未能读取 |

## 二、最有参考价值的：mt5-gold-scalper-ea（149 星）

### 它的核心设计

**双策略按 ADX 分流：**
```
ADX < 20  → 均值回归（Z-Score）
ADX > 25  → 趋势突破（Donchian）
20~25     → 空档（不交易）
```

**均值回归参数：**
- `InpEntryZ = 2.4`：Z-Score 偏离 2.4 倍标准差才入场
- `InpExitZ = 0.3`：Z 回到 0.3 以内平仓
- `InpMRAdxFilter = 20`：ADX 低于 20 才算震荡
- `InpMRSLPoints = 800`：固定 800 点止损（约 8 美元）
- `InpMRTrailingATR = 1.5`：1.5 ATR 追踪
- `InpMAPeriod = 20`：布林带/MA 周期 20

**风控设计（值得学习）：**
- 动态权益分档（`InpUseDynamicRisk`）
- 最大点差 50 点（约 0.5 美元）过滤
- 新闻过滤：红色数据 60 分钟前后不交易
- 亏损后冷却 10 根 K
- TP 挂在券商端（server-side limit），防断线

### 和你的 v046 对比

| 维度 | v046 | mt5-gold-scalper |
|---|---|---|
| 震荡识别 | overlap + vol_rank + VR | ADX < 20 |
| 入场 | 信号K突破确认 | Z-Score > 2.4 |
| 出场 | TP1 平 20% + 结构移损 + 时间止损 | Z 回到 0.3 + ATR 追踪 |
| 周期 | M15 | M1 |
| 风险 | 固定 1% | 动态权益分档，均值回归 10%、突破 3% |
| 点差过滤 | 无 | 有（50 点上限） |

**关键差异：它用 ADX 做「震荡/趋势」二分类，你用价格结构（overlap）+ 统计（vol_rank/VR）。**
ADX 是更传统的做法，但 ADX 滞后性更强。

**它的风险比例惊人**：均值回归单笔 10%、突破 3%——这远超常规，说明它是激进型 M1 剥头皮设计，不适合你的账户规模。

### 可直接借鉴的三个点

1. **点差过滤**：你的引擎没有这个。黄金点差在新闻时段会从 20 点飙到 100+ 点，
   加一个 `max_spread` 过滤能避免最差成交。这是个明确可做的改进。
2. **盈亏比与 Z-score 的对应**：它要求 Z=2.4 才入场、Z=0.3 平仓，本质是「偏离越极端越安全」。
   你的 `range_fade` 只要求信号K确认，没有「偏离程度」门槛——可以考虑加。
3. **ADX 作为震荡判据的对照**：可以在你的引擎里加一个 ADX 过滤，和现有的 overlap 闸门做 A/B 对比，
   看哪个更准。

## 三、ReTrade：Opening Range Breakout（工程规范优秀）

**逻辑清晰：**
- 取纽约 9:30-9:35 的五分钟作为一个合成 K 线，得 `or_high` / `or_low` / `or_mid`
- 用 `or_close` 相对 `or_mid` 决定偏向（在 mid 上方只做多，下方只做空）
- 等第一次突破 `or_high`（做多）或跌破 `or_low`（做空）入场
- 止损放区间另一侧，止盈按 R 倍数

**和伦敦双K策略同构**——都是「用开盘前 N 根定义区间，突破入场，顺势过滤」。

**可借鉴**：它的**代码结构**（`src/strategy/`、`src/risk/position_sizing.py`、`src/execution/costs.py` 分离）
比 PA_Agent 更模块化。你的引擎把所有逻辑塞在 `engine/core.py` 和一些 setup 里，可读性不如它。

## 四、GoldTraderEA：反面教材

14 种技术混在一起（K线形态、图表形态、谐波、艾略特波浪、Wolfe 波浪、背离、枢轴点、支撑阻力、成交量、时间分析、多周期……）。

**这类「什么都做」的 EA 几乎必然过拟合**——14 个信号源、每个都有参数，组合空间大到无法验证。
而且它有 18 个 `.mqh` 文件、1 个星标——没人验过。

**教训**：你现在的 v046 有 4 个 setup（2 个启用）+ 4 个过滤器，已经接近复杂度上限。
再加就要警惕。

## 五、建议

### 立即可做（成本低、逻辑清晰）

**1. 加点差过滤**
```python
# 在 filter 链里加一个
class SpreadFilter:
    def __call__(self, sig, ctx, i):
        if ctx.bars.spread[i] > max_spread:
            return 'spread_too_wide'
```
黄金在新闻时段的点差能到 100+ 点，这会直接吃掉盈亏比。

**2. ADX 与 overlap 的 A/B 对比**
在现有引擎加一个 ADX 过滤器（`ADX < 20` 视为震荡），和 v046 的 overlap 闸门对比。
看哪个能更准确地识别「该做/不该做」的震荡段。

### 中期考虑

**3. 给 range_fade 加「偏离程度」门槛**
参考 Z-score 思路，要求价格偏离区间中轴/EMA 达到一定倍数才做 fade，
而不是只看信号K。这和你 v045 的 overlap 闸门是不同维度。

### 不建议

- 抄 GoldTraderEA 那种「14 种技术混合」（必然过拟合）
- 抄 M1 剥头皮（你的 M15 + 1% 风险体系完全不同，且 M1 点差占比太高）
- 抄它的 10% 风险比例（对 600U 账户是自杀）

## 六、总结

**这轮最实用的发现是两个具体可测的改进：点差过滤、ADX vs overlap 对比。**

EA 代码的价值不在策略本身（多数是商业产品包装），而在于**它们暴露了工程细节**——
点差上限、新闻过滤、冷却期、券商端 TP，这些「脏活」你的引擎还没做。
