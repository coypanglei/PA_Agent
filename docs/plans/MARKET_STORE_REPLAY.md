# K 线库 + delta Stage1 + 回放测 token

## 已实现

| 组件 | 路径 |
|------|------|
| SQLite：`pa_bars` / `pa_bar_features` / `pa_analysis_runs` | `pa_agent/data/market_store.py` |
| 分析时 upsert + 落盘 run | `two_stage.submit`（`market_data.enabled`） |
| Stage1 `delta` 单轮 prompt | `prompt.stage1_mode: "delta"` |
| 回放 CLI | `tools/pa_replay.py` → `logs/replay_token.jsonl` |

默认库文件：`logs/market_data.sqlite`。

## 配置（`config/settings.json`）

```json
"prompt": {
  "stage1_mode": "delta",
  "stage1_window_bars": 40
},
"market_data": {
  "enabled": true,
  "persist_on_analysis": true
},
"mt5_execution": {
  "enabled": false
}
```

- `stage1_mode`：`full` | `continuation`（默认，兼容旧行为）| `delta`
- 实盘 headless 可保持 `continuation`；测 token 时用 `delta` + replay

## 关实盘、对比 token

```powershell
# 仅估算 prompt（不调 API）
python tools/pa_replay.py --steps 8 --mode delta --prompt-only
python tools/pa_replay.py --steps 8 --mode continuation --prompt-only

# 真实 API（已强制关闭 mt5 enabled / inbox）
python tools/pa_replay.py --steps 3 --mode delta --call-api
```

看 `logs/replay_token.jsonl` 与 `logs/token_usage.jsonl`。

## 后续

- 按 `ts_open` 从库重放 snapshot API（不依赖 MT5 历史拉取）
- Stage2 同样缩 K 窗口
- 可选同步到现有 `audit_postgres_dsn`