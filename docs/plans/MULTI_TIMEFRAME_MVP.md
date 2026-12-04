# XAUUSD 双周期 MVP：15m 执行 + 1h 只过滤

> 状态：**策略已定**。代码逐步接入（C1/A1 起）。

## 拍板结论

| 周期 | 角色 | LLM | MT5 |
|------|------|-----|-----|
| **15m** | 主交易周期 | 收盘后 Stage1+2（无仓时） | 可限价/突破/市价 → inbox |
| **1h** | 上位 **状态 + 过滤** | 同步开发与测试；运行时产出 `htf_filter_state` | **禁止下单**（`htf_execute_orders=false`） |

其它约定（与总路线图一致）：

- **持仓期**：程序 trail / serve，**不 call 模型**（`skip_analysis_when_exposure`）。
- **单品种**：XAUUSD；`max_positions_per_symbol=1` → 只有 15m 产生新仓。
- **1h 作用**：例如上涨尖峰 active、climax、transition_risk → 挡 15m 逆势/加空类计划（待 `MarketStateV1` + C1）。

## 配置（`general`）

```json
"last_timeframe": "15m",
"execution_timeframe": "15m",
"filter_timeframe": "1h",
"htf_filter_enabled": true,
"htf_execute_orders": false
```

- `last_timeframe`：headless **当前 loop 周期**（仍为 15m）。
- 1h 分析 **不** 单独起第二个下单 headless，除非将来只做诊断落盘。

## 实现顺序（相对原路线图）

1. **C1** §9.0P 盖帽程序挡（15m Stage2）；扩展 **同样规则读 1h 预计算 caps**（无 1h LLM 时先用 `detect_spike(frame_1h)` 等）。→ ✅ `cap_9_0p.py` + `stage2_normalizer` + `fetch_filter_frame` + Stage2 prompt 块
2. **A1** `MarketStateV1`：`timeframe` + 可选 `htf_filter` 子对象（1h cycle/spike/caps）。
3. **Headless 单进程**：在 15m 收盘跑全量前 **MT5 短连拉 1h**（`two_stage.submit`）。→ ✅
4. **M3** `TradingPlanV1` 仅 **15m** 写 MT5；1h 只追加 `plan.htf_caps[]` 审计字段。

## 验收（M3）

- [ ] 15m 一笔 demo 全链路（plan → 执行 → trail）。
- [ ] 1h bull spike active 回放：15m 空单被程序挡（即使模型想空）。
- [ ] 1h 进程/缓存 **从未** 写入 `mt5_execution` inbox。
- [ ] 单元测试 `parametrize timeframe=["15m","1h"]` 指标一致。

## 非目标（本 MVP）

- 1h 独立 magic、1h 挂单。
- 持仓期 1h/15m 双模型复核。
- 第二套 headless 同时抢仓。