# PA → MT5 优化路线图

> 状态：执行中。已完成项会标注 ✅。

## P0 — 执行与信号时效

| # | 项 | 状态 | 说明 |
|---|-----|------|------|
| 1 | **执行前规则闸门** | ✅ | `execution_gate.py`：MT5 tick + 15m K1，限价/市价/突破；见 `mt5_execution.execution_gate_*` |
| 2 | 决策最大有效期 | 待做 | `decision_ts`；超 8min 或下一根 15m 前未执行 → 撤挂单 / 跳过 inbox |
| 3 | 限价偏离 ATR 策略细化 | 部分 | 闸门已含 `gate_max_entry_deviation_atr`；可再加分方向 asymmetry |
| 4 | stale 转市价 / 跳过配置 | 部分 | `gate_crossed_limit_action`: skip \| market |

## P1 — 15m 节奏与 PA 触发

| # | 项 | 状态 | 说明 |
|---|-----|------|------|
| 5 | 收盘后提交 + 缓冲 | 待做 | 「等待最新 K 线收盘后再提交」+ 持续跟踪 |
| 6 | 增量分析降延迟 | 部分 | `stage1_mode=delta` + `market_store` + `pa_replay` 测 token |
| 7 | 分析完成才写 inbox | 已有 | Stage2 保存后 hook |
| 7b | PA 启动自动 serve | ✅ | `auto_start_serve_with_pa`；日志 `logs/mt5_serve.log`；关 PA 停 serve |

## P2 — 仓位与重复信号

| # | 项 | 状态 | 说明 |
|---|-----|------|------|
| 8 | 新单前撤旧挂单 | ✅ | `cancel_pending_before_new_entry` |
| 9 | 不下单撤挂单 | ✅ | `cancel_pending_when_no_order` |
| 10 | 有仓不叠新单 | ✅ | `allow_new_entry_only_when_flat` |
| 11 | plan ↔ MT5 对账 | 待做 | 手动删单时清理 `mt5_open_plans` |

## P3 — XAUUSD / 风险

| # | 项 | 状态 | 说明 |
|---|-----|------|------|
| 12 | 单笔 TP1 部分 + trail | ✅ | `entry_legs_mode: single_tp1_trail`（省双开手续费） |
| 12b | 双腿最小手数 | 待做 | 仅 `tp1_trail` 模式 |
| 13 | 时段 / ATR 过滤 | 待做 | 低波动不执行 |
| 14 | 滑点与 symbol 后缀 | 运维 | TMGM `XAUUSD` |

## P4 — 产品与成本

| # | 项 | 状态 | 说明 |
|---|-----|------|------|
| 15 | 分析耗时 vs 15m | 观测 | 目标 &lt;12min；否则闸门频繁 skip |
| 16 | **Stage2.5 轻量复核** | 待做 | 无 LLM 闸门优先；可选小 JSON 撤单/改价 |
| 17 | 持仓 §12/§13 短分析 | 待做 | 15m 收盘 hold/tighten/exit，非全量 PA |
| 18 | 执行审计 + 报告 | ✅ | `execution_audit.py`、sidecar `records/mt5_audit/`、`tools/pa_execution_report.py` |

## 设计备忘（分析完是否再分析）

- **入场**：不在 Stage2 后再跑全量 PA；用 **执行前闸门**（规则）+ 可选 Stage2.5。
- **离场**：TP1 / B trail / SL；全量 PA 仅作 15m 持仓复核（待做）。
- **15m 结构** vs **tick**：结构位按 15m；是否仍可成交用执行时刻 K1+tick。
