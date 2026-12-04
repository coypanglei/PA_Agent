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

## 周期默认值

| 参数 | 15m | 1h |
|------|-----|-----|
| 执行 | ✅ | ❌（`htf_execute_orders=false`） |
| 过滤 | — | ✅ 程序尖峰/AIL/AIS |
| 结构冷却根数 | `structure_flip_cooldown_bars`（默认 3） | 同左（按各自 K 线根数） |