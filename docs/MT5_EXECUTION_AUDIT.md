# PA → MT5 执行审计

## MT5 连接（IPC）

- PA 图表与 **serve**（inbox/trail）通过 `logs/.mt5_ipc.lock` **轮流**访问 MT5 API，避免 `-10004 No IPC connection`。
- 界面「数据来源」旁 **●**：灰=未知，绿=拉数正常，红=断连或通道忙。
- 修改连接逻辑后需 **重启 PA**。

## 数据在哪

| 路径 | 作用 |
|------|------|
| `logs/mt5_execution.jsonl` | 时间线事件（一行一条 JSON） |
| `records/mt5_audit/{record_id}.json` | 单笔决策 sidecar（意图 + 最新 gate/execute + compliance） |
| `records/mt5_inbox/processed|skipped/` | Stage2 原始 inbox 归档 |
| `logs/reports/mt5_execution_report_*.md` | `--save` 生成的汇总报告 |

## 常用命令

```powershell
cd PA_Agent
python tools/pa_execution_report.py --days 7
python tools/pa_execution_report.py --days 14 --save
python tools/pa_hourly_health_check.py --hours 1 --save
```

每小时任务（本机）：计划任务 `PA_Agent_HourlyHealth` → `tools/run_hourly_health_check.bat`；详见 `docs/plans/PA_HOURLY_HEALTH_CHECK.md`。

## 事件类型（jsonl `event`）

- `inbox_written` — PA 写入 inbox
- `gate_reject` — 执行前闸门拒绝（合规拒单）；常见 `reason_code`：`gate_limit_crossed`（限价已穿/误杀已放宽 resting）、`gate_k1_stop_invalidated`（止损被 K1 或现价否定）、`gate_context_unavailable`（MT5 读价失败）
- `inbox_execute` / `inbox_execute_fail` — serve 执行结果
- `cancel_pending_on_no_order` — Stage2 不下单撤挂单
- `tp1_partial_close` / `trail_sl_update` / `plan_closed` — 持仓管理

## strict 合规

sidecar 字段 `compliance.strict`：意图、闸门、执行结果是否自洽。  
闸门因 K1/RR 等**拒绝**下单通常仍为 `strict=true`。
