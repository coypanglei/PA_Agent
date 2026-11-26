# PA 每小时健康巡检计划

目标：在 **不打扰交易** 的前提下，每小时自动确认 PA + MT5 桥接是否正常，并对 **拒单是否合理** 做可审计分类。

---

## 1. 巡检范围（每次约 2–5 分钟）

| 维度 | 检查什么 | 正常信号 | 异常信号 |
|------|----------|----------|----------|
| **PA 进程** | `logs/pa_agent.log` 最近 1h 是否有 Stage1/Stage2/serve 相关日志 | 15m 收盘附近有分析记录 | 1h 内完全无日志且应有交易时段 |
| **MT5 通道** | `python tools/pa_mt5_bridge.py status` | connected=true，能读到 XAUUSD tick | 断连、symbol 失败、IPC 锁长期超时 |
| **Serve** | `logs/mt5_serve.log` 最近写入 | 有 inbox poll / trail 周期日志 | 长时间无更新或反复 `Mt5IpcLockTimeout` 退出 |
| **Inbox 积压** | `records/mt5_inbox/*.json`（根目录未归档） | **0 个** pending 文件 | 有 `.json` 超过 5 分钟未 processed/skipped |
| **执行链路** | `logs/mt5_execution.jsonl` 最近 1h | 有 `inbox_written` 时 **≤2s** 内跟 `gate_*` 或 `inbox_execute` | 只有 written、无后续；或 latency_sec > 60 |
| **拒单质量** | 同上 jsonl 的 `gate_reject` | 见 §2 分类 | 见 §2「需关注」 |

配置前提（当前）：`mt5_execution.enabled=true`，`execute_inbox_immediately=true`，`execution_gate_enabled=true`。

---

## 2. 拒单是否合理（分类规则）

对每条 `gate_reject`（含 `reason_code` + `gate.context` + `decision_intent`）：

### 2.1 合理拒单（预期，无需改代码）

| reason_code | 判定 |
|-------------|------|
| `gate_k1_stop_invalidated` | **非 resting 限价**，或 **现价 bid/ask 已穿止损** |
| `gate_rr_below_min` / `gate_trader_equation` | 执行价上 RR/方程不达标 |
| `gate_invalid_geometry` | 三价几何错误 |

### 2.2 可能误杀（需人工或改 gate）

| reason_code | 条件 |
|-------------|------|
| `gate_limit_crossed` | 做空 **entry > bid**，做多 **entry < ask**，且现价 **未** 穿 entry（K1 影线误杀类） |
| `gate_entry_deviation` | 同上 resting 限价，entry 在「等回调/反弹」一侧 |
| `gate_k1_stop_invalidated` | resting 限价，**仅 K1 影线** 碰止损，**bid/ask 未穿止损** |

### 2.3 基础设施问题（优先修环境）

| reason_code | 动作 |
|-------------|------|
| `gate_context_unavailable` | 查 MT5 是否开着、IPC 锁、PA 与 serve 是否抢通道 |
| `inbox_execute_fail` / retcode ≠ 10009 | 查券商规则、手数、距离 stop 过近 |

### 2.4 业务正常「无单」

- 仅 `cancel_pending_skipped`（Stage2 **不下单**）→ **不是故障**。
- 无 `inbox_written` 且 Stage2 多为不下单 → **正常**。

---

## 3. 告警阈值（建议）

| 级别 | 条件 | 建议动作 |
|------|------|----------|
| **P0** | 1h 内 ≥3 次 `gate_context_unavailable` | 重启 MT5 + 完全重启 PA |
| **P1** | inbox 根目录积压 ≥1 且 mtime > 5min | 查 serve 是否存活、`mt5_serve.log` |
| **P1** | 1h 内 ≥2 条「可能误杀」拒单 | 对照 sidecar，考虑 gate 规则或 prompt |
| **P2** | 1h 内有 `inbox_written` 但 0 次 execute 且 100% gate_reject | 跑 `--days 0.04` 报告，看 reason 分布 |
| **信息** | 仅 `cancel_pending_skipped` | 无动作 |

---

## 4. 执行方式（三选一或组合）

### 方案 A：Windows 任务计划程序（推荐，本地 7×24）

1. 每小时运行：

   ```powershell
   cd "D:\project\py_project\dsh plun\PA_Agent6.24（激进但机会多）\PA_Agent"
   python tools/pa_hourly_health_check.py --hours 1 --save
   ```

2. 输出：
   - 控制台摘要
   - 追加 `logs/health/pa_hourly_YYYYMMDD.jsonl`（一行 JSON）
   - 可选 `--save` 写 `logs/reports/pa_hourly_*.md`

3. 任务计划：触发器「每 1 小时」；条件「仅当用户已登录」；失败重试 1 次。

### 方案 B：Cursor `/loop 1h`（开发日人工开着 PA 时）

在 Agents 窗口：

```text
/loop 1h 运行 PA_Agent 的 pa_hourly_health_check.py（--hours 1 --save），总结 P0/P1 与最近拒单是否合理，有问题列出 record_id
```

适合白天盯盘，不适合关 IDE 后的夜间。

### 方案 C：Cursor Automation（云端定时 Agent）

- **触发**：Cron `0 * * * *`（每小时整点）
- **工具**：Shell + 读仓库内 `logs/`（需 Automation 能访问本机或改为推送到 Git 的 report  artifact — 本地日志默认不在云）
- **结论**：云端 Automation **无法直接读你本机 MT5/PA 日志**；若要用，需先把 `--save` 报告 **commit/push** 或发到 Slack/Webhook（二期）。

**推荐组合**：**A 为主**，B 作调试；C 等有远程日志再考虑。

---

## 5. 人工复核清单（每周一次，15 分钟）

```powershell
python tools/pa_execution_report.py --days 7 --save
python tools/pa_hourly_health_check.py --hours 168 --save
```

- 对比「可能误杀」占比是否下降（gate 改完后）
- 抽查 2 条 `records/mt5_audit/{record_id}.json` 与 UI 是否一致
- 确认 `min_rr` / `gate_max_entry_deviation_atr` 与策略一致

---

## 6. 落地阶段

| 阶段 | 内容 | 状态 |
|------|------|------|
| **P0** | `tools/pa_hourly_health_check.py` + 本文档 | 已提供 |
| **P1** | 本机任务计划程序注册 hourly 任务 | 已注册 `PA_Agent_HourlyHealth`，入口 `tools/run_hourly_health_check.bat` |
| **P2** | 拒单误杀规则与 gate 代码单测对齐（resting 限价） | 持续 |
| **P3** | UI 展示最近 `gate_reject` 摘要（可选） | 路线图 |

---

## 7. 相关命令速查

```powershell
cd PA_Agent
python tools/pa_mt5_bridge.py status
python tools/pa_hourly_health_check.py --hours 1
python tools/pa_execution_report.py --days 1
```

审计说明见 `docs/MT5_EXECUTION_AUDIT.md`。
