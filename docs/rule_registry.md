# PA 规则台账 v0（XAUUSD 15m 执行 + 1h 过滤）

| ID | 规则 | 来源 | 指标/模块 | 裁决 |
|----|------|------|-----------|------|
| R-SPIKE-01 | 上涨尖峰进行中只做多 | 二元决策 §3.2 | `spike_stage`, `cycle_position` | 模型+prompt |
| R-CAP-SHORT | §9.0P 逆势侧做空盖帽 | 二元决策 §9.0P | `cap_9_0p.short_side_*` | **程序** `apply_9_0p_cap_guard` |
| R-CAP-LONG | §9.0P 逆势侧做多盖帽（对称） | 二元决策 §9.0P | `cap_9_0p.long_side_*` | **程序** |
| R-HTF-1H | 1h 上位过滤（无 LLM） | MULTI_TIMEFRAME_MVP | `MarketStateV1.htf` | **程序** |
| R-STATE-V1 | 每轮程序状态向量 | A1 | `compute_market_state_v1` → `AnalysisRecord.program_market_state` | **程序** |
| R-CONT-FLIP | 同结构位反手冷却 | §9.0P 连续性 | `decision_continuity` | **程序** |
| R-CONT-CHASE | 未失效下同向追价改挂 | §9.0P 盖帽补充 | `continuity_violation_reason` | **程序** |
| R-CONT-WAIT | 未失效+限价未触发默认不下单 | `decision_continuity` | 上下文块 | 模型默认+程序反手/追价 |
| R-RR | RR≥配置、几何三价 | §10 / `trade_metrics` | validator + MT5 gate | **程序** |
| R-K1-STOP | 止损相对 K1 | stage2_normalizer | K1 high/low | **程序** |
| R-EXPO | 有仓跳过 LLM | settings | `should_skip_headless_analysis` | **程序** |

## 形态规则台账（视频规则 → 可核对规则）

来源：E32 双顶和双底 / E13 突破测试和等距目标 / E16 三角形 / E28-29 楔形。
实现：`pa_engine/features/pattern_rules.py`（规则判定）与 `patterns.py`（检测器）。
状态码：`satisfied` 条件成立 / `violated` 曾成立已失效 / `pending` 结构在待确认 / `not_applicable` 窗口内无该结构。
程序输出：`program_features.pattern_rules`（每条含 id / family / condition / status / detail / evidence），
并在阶段一提示词中渲染为「形态规则判定」块。

| ID | 规则 | 条件 | 来源 | 裁决 |
|----|------|------|------|------|
| R-DT-01 | 双顶结构 | 两个确认摆动高点价差 ≤ 0.5×ATR，中间有反向摆动低点（颈线） | E32 §定义放宽 | 程序 |
| R-DT-02 | 双顶颈线确认 | 收盘跌破两高点之间的回调低点 | E32 | 程序 |
| R-DT-03 | 双顶失效 | 收盘站上第二个高点 | E32 §失效 | 程序 |
| R-DT-04 | 双顶等距目标 | 目标 = 颈线 −（最高点 − 颈线） | E32 / E13 | 程序（仅结构参考） |
| R-DT-05 | 双顶背景 | 趋势中为双顶熊旗（顺势 H2/L2）；趋势末端为反转候选（仅诊断） | E32 §小的是旗形 / E31 | 程序（证据，不改 direction 门控） |
| R-DB-01 | 双底结构 | 两个确认摆动低点价差 ≤ 0.5×ATR，中间有反向摆动高点（颈线） | E32 §定义放宽 | 程序 |
| R-DB-02 | 双底颈线确认 | 收盘升破两低点之间的反弹高点 | E32 | 程序 |
| R-DB-03 | 双底失效 | 收盘跌破第二个低点 | E32 §失效 | 程序 |
| R-DB-04 | 双底等距目标 | 目标 = 颈线 +（颈线 − 最低点） | E32 / E13 | 程序（仅结构参考） |
| R-DB-05 | 双底背景 | 趋势中为双底牛旗（顺势 H2/L2）；趋势末端为反转候选（仅诊断） | E32 §小的是旗形 / E31 | 程序（证据，不改 direction 门控） |
| R-BT-01 | 突破测试 | 收盘突破前 20 根极值后，价格回到突破位（±0.15×ATR） | E13 突破测试和等距目标 | 程序 |
| R-WG-01 | 楔形/三角代理 | 最近三个摆动高点/低点同向推进且边界收敛（三推代理） | E28/E29 楔形 / E16 三角形 | 程序（代理，仅结构提示） |

### 口径与边界
- 这些规则只描述**结构是否成立**，不构成方向性优势：验证显示等距目标命中率（69.5%）与
  VOL 随机镜像零模型（69.8%）几乎相同（见 `research/pa_pattern_validation/PATTERN_VALIDATION_REPORT.md`）。
- `satisfied` 不等于可下单：方向门控（§9）、交易者方程（§10.3）、MTR 仅诊断等既有约束不变。
- 趋势中双顶/双底按旗形/H2·L2 解释；反转候选仍按文件25 仅诊断。

## 程序特征规则台账（旧特征 → 规则解释）

实现：`pa_agent/ai/feature_rules.py`；输出：`program_features.feature_rules`，
并在阶段一提示词中渲染为「程序特征规则判定」块。状态码与形态规则一致。

| ID | 规则 | 条件 | 来源 |
|----|------|------|------|
| R-BW-01 | 铁丝网/TTR 候选 | 铁丝网分数 ≥ 0.6（重叠、十字星占比、区间宽度、ATR 综合） | E17 / 文件21 |
| R-BO-01 | 突破质量 | wick_probe / close_breakout / failed / testing / surviving | E10–E14 / 文件18 |
| R-HL-01 | H/L 计数 | 自最近确认摆动高/低点起，回撤腿内触发次数；新极值清零 | E19 / 文件19 |
| R-SP-01 | 尖峰余波 | continued / pullback / origin_break_risk / sticky_reversal_risk | E18 / E12 |
| R-RG-01 | 区间位置 | 收盘在近 40 根包络中的分位：下/中/上三分之一 | E05–E09 |
| R-MM-01 | 等距目标可用性 | 仅 surviving 突破时，区间高度 MM 可作主要 TP2 | E13 / 文件23 |
| R-SC-01 | 多尺度方向冲突 | 近端 20 根净方向与背景 40–80 根净方向相反 | E20 / 诊断框架 |

这些规则只解释**程序已有判定**，不新增方向性结论；`satisfied` 不等于可下单。



## 周期默认值

| 参数 | 15m | 1h |
|------|-----|-----|
| 执行 | ✅ | ❌（`htf_execute_orders=false`） |
| 过滤 | — | ✅ 程序尖峰/AIL/AIS |
| 结构冷却根数 | `structure_flip_cooldown_bars`（默认 3） | 同左（按各自 K 线根数） |