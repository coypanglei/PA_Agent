# v026 / v030 双实例 dry-run 部署与告警

> 日期：2026-12-06 · 模拟盘（demo 账户 60142716）

## 1. 为什么需要实例隔离

两个参数版本要同时跑，必须互不干扰。原实现有四处共享：magic 段、状态文件、日志目录、看门狗任务。任一冲突都会导致：「A 的订单被 B 当作自己的」「状态互相覆盖」「日志混在一起」。

## 2. 已做的隔离改造

| 维度 | 改造 | 结果 |
|---|---|---|
| **magic 段** | `LiveConfig.magic_offset`，按 tag 的 crc32 % 90 生成 | v026→20270082，v030→20270038，互不重叠 |
| **状态文件** | `data/engine_state_<tag>.json` | 各自独立持仓账本 |
| **日志目录** | `logs/engine/<tag>/` (events/trades/health/notify) | 各自独立 |
| **启动脚本** | `start_engine_live.ps1 -Tag` | 按 tag 查进程、定路径 |
| **看门狗** | 每实例一个计划任务 `PA_Engine_Live_Watchdog_<tag>` | 独立保活 |
| **VBS 启动器** | 接收 `[params] [tag]` 两个参数 | 支持多实例 |

## 3. 启动命令

```powershell
cd "D:\project\py_project\dsh plun\PA_Agent6.24（激进但机会多）\PA_Agent"

# 首次启动（dry = 只记录不真下单）
powershell -File tools\start_engine_live.ps1 -Params v026 -Tag v026 -Dry
powershell -File tools\start_engine_live.ps1 -Params v030 -Tag v030 -Dry

# 注册看门狗（每 10 分钟保活，静默）
powershell -File tools\register_engine_watchdog.ps1 -Params v026 -Tag v026
powershell -File tools\register_engine_watchdog.ps1 -Params v030 -Tag v030

# 停止（写 STOPPED 标志，看门狗不再拉起）
New-Item -ItemType File -Force logs\engine\STOPPED
```

## 4. 监控：四层保障

### 第一层：引擎自身告警（PushPlus）

| 级别 | 触发条件 |
|---|---|
| **P0** | 下单/改止损失败、连续报错 3 次、风控熔断 |
| **P1** | 成交、TP1 保本、平仓、引擎启动/恢复 |
| **P2** | 每交易日收盘后一份日报 |

**已修复的问题**：pushplus.plus 的 HTTPS 会间歇性 TLS 握手失败（`UNEXPECTED_EOF`），已加 **HTTPS 失败自动降级 HTTP** 的兜底。实测走 HTTP 返回 `code=200` 正常。

### 第二层：独立健康检查 `tools/eng_live_monitor.py`

```powershell
python tools/eng_live_monitor.py            # 检查 v026 + v030
python tools/eng_live_monitor.py --tag v026 --no-notify   # 只打印不推送
```

检查项：

| 项 | 判据 | 级别 |
|---|---|---|
| 进程存在 | 找不到 `eng_live --tag <tag>` | **P0** |
| health 新鲜度 | 超过 15 分钟未更新 | **P0** |
| 连续报错 | errors ≥ 3 | **P0** |
| K 线停滞 | 超过 12 根 M15（3 小时）未处理 | **P1** |
| 持仓摘要 | 有持仓时提示当日 R 与连亏 | P2 |

**已处理周末**：XAUUSD 周五 21:00 UTC 至周日 22:00 UTC 休市，该窗口内不报 K 线停滞。

### 第三层：看门狗自动重启

计划任务每 10 分钟检查：
- 进程不在 → 重启 + P0 推送
- health 超过 300 秒未更新 → 强制重启 + P0 推送
- MT5 终端关闭 → 先拉起 terminal64，再重启引擎

### 第四层：对账（人工，每周）

```powershell
python tools/eng_reconcile.py --params v026 --since 2026-12-06
```

对比实盘成交与回测预期，看滑点、出场、R 是否吻合。

## 5. 判据：什么时候判定「有问题」

### 立即停机（P0）

1. 引擎进程反复退出（10 分钟内重启 3 次以上）
2. 下单或改止损返回非 0 retcode
3. 连续亏损达到风控上限（`max_daily_loss_pct` / `max_consecutive_losses`）
4. 持仓没有券商侧止损（保护失效）

### 需要人工复核（P1）

1. 连续 2 个交易日无成交（可能行情不适配，也可能门控过严）
2. 单日亏损超过 3%
3. 滑点中位数超过 0.05 ATR

### 判定策略失效（四周观察期）

| 指标 | 阈值 | 动作 |
|---|---|---|
| 交易数 | < 10 笔 / 4 周 | 样本不足，延长观察 |
| 期望 R | < 0 | 复核是否继续 |
| 最大回撤 | > 15R | **停做**，回炉 |
| 实际滑点 | > 0.05 ATR | 按成本报告判定失效 |

## 6. 当前状态

| 实例 | magic | 状态文件 | 日志 | 模式 |
|---|---|---|---|---|
| v026 | 20270082 | `engine_state_v026.json` | `logs/engine/v026/` | dry |
| v030 | 20270038 | `engine_state_v030.json` | `logs/engine/v030/` | dry |

**周五至周日为休市期，两个实例不会产生交易，属正常。**

## 7. 下一步

1. 周一（2026-12-07）开盘后观察是否正常生成信号
2. 运行 `python tools/eng_live_monitor.py` 确认健康
3. 一周后对比两个实例的成交与回测预期
4. dry 跑满 4 周、满足判据后才考虑切真实下单（去掉 `-Dry`）
## 8. 切换为实盘模式（2026-12-06 22:30）

### 变更

| 项 | 之前 | 现在 |
|---|---|---|
| v005 | 实盘运行 | **已停**（看门狗 PA_Engine_Live_Watchdog 已注销） |
| v026 | dry | **实盘**（dry=False），PID 33284 |
| v030 | dry | **实盘**（dry=False），PID 8828 |
| 看门狗 | 仅 v005 一个 | `PA_Engine_Live_Watchdog_v026` + `_v030`，各 10 分钟 |

### 订单备注区分实例

订单 comment 格式改为 **`pe:<tag>:<signal_id>`**（截断到 MT5 上限 31 字符）：

```
pe:v026:2026-12-07_09-15-00_XAU
pe:v030:2026-12-07_09-15-00_XAU
```

平仓备注仍为 `pe:close:<前8位>`。

**为什么重要**：
- 终端里一眼看出订单属于哪个版本
- 对账时按 tag 过滤，不会混
- `_parse_comment` 已兼容两种格式（`pe:<id>` 旧格式、`pe:<tag>:<id>` 新格式）

**匹配逻辑同时改为 ticket 优先**：MT5 注释会被截断，光靠 comment 字符串匹配可能误认，所以 `_order_of` / `_position_of` 先用保存的 ticket/order 号核对，comment 只作兜底。

### 当前运行状态

| 实例 | PID | magic | 状态文件 | 日志 | 模式 |
|---|---|---|---|---|---|
| v026 | 33284 | 20270082 | `engine_state_v026.json` | `logs/engine/v026/` | **实盘** |
| v030 | 8828 | 20270038 | `engine_state_v030.json` | `logs/engine/v030/` | **实盘** |

两个实例 health.json 均为 `dry: false, errors: 0`。

### 为什么这样更真实

模拟盘（demo 账户 60142716）的撮合与滑点与真实账户一致，只是资金是虚拟的。因此：
- 成交价、滑点、点差、拒单都与实盘相同
- 能看到真实的挂单、部分成交、止损触发行为
- 对账时直接对比 `eng_reconcile.py` 的回测预期与券商实际成交

### 风控提示

两个实例都会**真实下单**（虽然资金是虚拟的）。注意：
1. 两个实例各自 1% 风险，合计最大敞口约 2%/笔、6%/多笔（各自 max_concurrent=3）
2. 若需紧急停止：`New-Item -ItemType File -Force logs\engine\STOPPED` 并 kill 两个 PID
3. 单独的 STOPPED 文件会同时阻止两个看门狗拉起
