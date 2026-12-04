# PA 引擎重建计划（pa_engine）

> 本文件是重建工作的**唯一规格**。任何模型/人接手前先读完本文件，再看 `PROGRESS.md` 找下一个未完成任务。
> 改规格必须改本文件并在 `PROGRESS.md` 的「决策日志」记一条；不要只在代码里偏离。

---

## 0. 接手须知（给下一个模型）

1. 先读：本文件全文 → `PROGRESS.md` → 当前任务列出的「输入文件」。
2. 只做 `PROGRESS.md` 里状态为 `todo` 且依赖已 `done` 的任务；开工时改成 `doing`，完成后改 `done` 并填「产出 / 验证命令」。
3. 每个任务的验收 = 它列出的测试命令全部通过。没有测试的任务不算完成。
4. **不要动旧系统**（`pa_agent/` 与 live 进程）直到阶段 P8。旧系统仍在模拟盘跑，见 §9。
5. **不要运行全量 `pytest tests/`**。只跑 `pytest tests/engine -q`。旧测试会碰 `config/settings.json`（含密钥，有 `tests/conftest.py` 护栏，但别依赖它）。
6. 不要打印、复制或提交 `config/settings.json` 的内容。
7. Windows + PowerShell 环境：不要用 `python -c "..."` 带复杂引号，写成脚本文件再跑。

---

## 1. 目标与原则

### 1.1 目标

把「LLM 给出完整订单 → 程序执行」改成「**程序产生全部可交易信号 → LLM 仅做可选的分类/否决**」，并且：

- 同一份代码既跑回测又跑实盘（事件驱动，Broker 适配器可替换）。
- 每次改动指标/参数都生成一个**参数版本**，回测报告可两两对比，给出「变好/变坏/看不出」的统计结论。
- LLM 的贡献单独可测：同一时段跑 `llm=off` 与 `llm=cached`，差值就是 LLM 的边际价值。

### 1.2 职责边界（硬规则）

**判定标准：凡是能由 OHLCV + 时间 + 账户状态确定性算出的东西，一律程序算。LLM 永远不输出价格、手数、订单类型、止损止盈。**

| 内容 | 归属 | 说明 |
|---|---|---|
| ATR、EMA、K 线分类、信号棒质量 | 程序 | `features/` |
| 摆动高低点、H/L 计数、铁丝网、通道拟合、尖峰 | 程序 | `features/`，确认有滞后，禁止未来函数 |
| 市场状态（趋势/通道/区间/转换/尖峰）、Always-In | 程序（基线） | `regime/`；LLM 可提供**另一套标签**用于对比或覆盖，见 §6 |
| 支撑/阻力候选区域、区域打分 | 程序 | `zones/` |
| setup 识别、触发、入场、止损、止盈、有效期 | 程序 | `setups/` 状态机 |
| 仓位、总敞口、日亏、连亏 | 程序 | `risk/` |
| 下单、TP1 半仓、保本、追踪 | 程序 | `exec/`，回测与实盘同一份 `position_manager` |
| 楔形/最终旗形/MTR 等形态“质量”、背景是否适合做某类 setup | **LLM（可选）** | 只输出枚举，见 §6 |
| 程序触发后的最后否决 | **LLM（可选）** | 只能 `allow` / `veto` + 枚举原因 |

LLM 字段若将来能被某个指标稳定替代，就把它移到程序侧，并在回测里证明替代后不变差。

### 1.3 不背历史包袱

- 新代码放在新包 `pa_engine/`，**不 import `pa_agent.*`**。需要旧逻辑时，复制函数到新包、清理、补测试（尤其是无未来函数测试）。
- 旧的提示词体系（`prompt_engineering/` 9 万字框架、二元决策树、§9.0P、shadow lanes、delta 会话）**不迁移**。新 LLM 提示词从零写，短、只问枚举。
- 旧系统在 P8 切换后整体归档删除。

---

## 2. 已知事实与坑（必须遵守）

| 坑 | 规则 |
|---|---|
| MT5 `copy_rates_*` 返回**时间升序**，最后一根是未收盘 K | 新包内只通过 `data` 层拿「已收盘 K 线」，不允许业务代码直接索引原始 rates |
| MT5 bar 时间、`deal.time`、`tick.time` 是**券商服务器时间**（TMGM 约 UTC+2/+3），不是 UTC | 数据层落盘前统一转成 UTC 毫秒，列名 `ts_utc_ms`；偏移用 tick 时间与本机 UTC 对比得出，并按日期缓存（夏令时会变） |
| Windows 下 `os.replace` 时读者会拿到 `PermissionError` | 状态文件读写用原子写 + 带重试的读（可复制 `pa_agent/util/atomic_io.py`） |
| 最小手数向上取整会让实际风险超标 | 风控层算实际风险，超过目标 × `max_risk_overshoot_ratio` 拒单 |
| 本机进程掉线 → 只剩初始止损 | 实盘下单必须带券商侧硬止损 **和** 远端止盈（默认 3R），本机管理只做改善 |
| 旧测试曾把 live `config/settings.json` 覆盖成默认值 | 新包配置独立放 `config/engine/`，测试只用 `tmp_path` |
| 同一 bar 内止损与止盈/入场先后不可知 | 回测有 M1 数据时用 M1 判定；没有就按**最坏情况**（先止损） |

---

## 3. 目标架构

### 3.1 数据流（每根 15m K 线收盘触发一次）

```
data(已收盘K, UTC) → features → regime → zones → setups(状态机推进)
      → [可选] llm.context（按小时缓存） → setups 过滤
      → 触发事件 → [可选] llm.veto（按触发缓存） → risk → broker(sim|mt5)
broker 成交/价格事件 → position_manager(TP1/保本/追踪) → ledger
```

- `pa_engine/engine/core.py` 的 `Engine.on_bar_close(bars, features, i)` 是唯一入口；回测循环调用它，实盘在每根 K 线收盘时调用它。
- 盘中事件：回测由 `SimBroker.process_bar(i)` 处理（有 M1 用 M1 子 K，否则最坏顺序）；实盘由 `Mt5Broker.sync(engine)` 每 2 秒处理（成交、TP1→保本、平仓结算）。
- **一个信号只开一张券商单**：SL=止损、TP=远端目标挂在券商侧。价格到 TP1 时引擎对同一张单平掉 `tp1_frac` 的手数，再把剩余仓位移到保本并追踪。进程挂掉时仍有止损和远端止盈保护，只是 TP1 部分平仓会等到进程恢复。回测以手数比例 `tp1_frac` 模拟同样结构。
- 信号过期按时间（`Signal.expires_ts`），不按 K 线下标，回测和实盘一致。

### 3.2 目录（已实现，以此为准）

```
pa_engine/
  config.py            Params（pydantic，extra=forbid）、load_params、with_overrides、apply_cli_overrides、sha()
  core/types.py        BarFrame Zone Signal Leg Position Trade
  core/ids.py          stable_id（信号 id = setup+方向+K线时间+区域，实盘与回测可逐个对上）
  data/server_time.py  券商时间<->UTC（纽约收盘规则 UTC+2/+3，拉数据时用 tick 校验）
  data/mt5_history.py  从 MT5 拉 K 线 → parquet（去掉未收盘 K）
  data/store.py        parquet 读写、SymbolSpec、load_frame
  data/quality.py      质量检查、密集数据起点
  features/compute.py  全部指标 + regime（向量化、因果；摆动点在确认 K 上才出现）
  zones/build.py       某根 K 时已知的区域（确认摆动点 + 前一券商日高低），合并、取最近 N 个
  setups/base.py       Ctx、make_signal（止损下限/上限、R 目标、到期）
  setups/library.py    trend_pullback / range_fade / failed_breakout / breakout_retest + scan()
  exec/rules.py        保本、追踪（纯函数，回测实盘共用）
  exec/sim_broker.py   回测撮合（点差、滑点、跳空、最坏顺序、M1 子 K）
  exec/mt5_broker.py   实盘撮合（一张单：SL+远端 TP 挂券商，到 TP1 引擎部分平仓并移保本；到期、改 SL、成交历史算 R）
  risk/guard.py        R 单位的总敞口/日亏/连亏/并发上限
  risk/sizing.py       总手数 + TP1 部分平仓手数 + 最小手数超标拒单（仅实盘）
  engine/core.py       Engine、Broker 协议、EventLog、时段/21:00 平仓
  engine/state_store.py 实盘状态 data/engine_state.json（原子写、重启恢复）
  llm/veto.py          可选 LLM 否决（off/cached/live + sqlite 缓存），prompts/veto_v1.txt
  backtest/runner.py   run_backtest
  backtest/report.py   指标、分组、Markdown
  backtest/money.py    R → 金额：实盘同一套手数规则（复利、取整、补手、超标跳过），TP1 部分和剩余分别按各自出场价
  backtest/html_report.py 自包含 HTML（内联 SVG）：净值/回撤/累计 R/月度/按 setup/逐笔明细/口径说明
  backtest/reconcile.py 实盘 vs 回测：信号逐个对照 + 成交逐笔对照（滑点、出场、R、金额）+ 两条累计盈亏曲线
  backtest/compare.py  A/B：周度配对 bootstrap + 每笔期望 bootstrap + 差异归因
  backtest/registry.py 固定切分 config/engine/splits.json、registry.jsonl
  backtest/api.py      DataSet（数据只读一次、特征缓存）、backtest()
  live/runner.py       实盘循环、health.json、events.jsonl、trades.jsonl
config/engine/params/v001.json   参数版本（每次改动新建 vNNN.json，parent 指向旧版）
config/engine/splits.json        train/validate/holdout 边界（自动生成，holdout 运行会被记录）
tools/eng_fetch_history.py eng_backtest.py eng_compare.py eng_sweep.py eng_reconcile.py eng_live.py
tools/start_engine_live.ps1 stop_engine_live.ps1   计划任务 PA_Engine_Live_Watchdog 每 10 分钟调用 start -Watchdog
tools/eng_notify.py              手动/看门狗推送一条 PushPlus
  notify/pushplus.py   PushPlus 通道（后台线程、按 key 去重、P1/P2 每日上限，记录 logs/engine/notify.jsonl）
  notify/alerts.py     哪些事件推送、怎么写（规则见 §7.1）
tests/engine/                    pytest tests/engine -q
data/history/  reports/backtest/  logs/engine/  data/engine_state.json  data/llm_cache.sqlite（均 gitignore）
```

### 3.2.1 操作手册

```
python tools/eng_fetch_history.py                         # 更新历史（实盘进程也会把新 K 线写回 M15 parquet）
python tools/eng_backtest.py --params v002 --period train [--equity 2700] [--commission 0]
                                                          # 单次回测 → reports/backtest/<run_id>/report.md、report.html、trades_money.csv
python tools/eng_backtest.py --params v001 --period validate --set exits.tp1_r=1.5
python tools/eng_compare.py v001 v002 --period validate   # 结论 better/worse/inconclusive
python tools/eng_sweep.py --params v001 --param exits.tp1_r --values 0.8 1 1.5 2
python tools/eng_sweep.py --params v001 --ablation        # 逐个关掉组件看边际贡献
python tools/eng_sweep.py --params v001 --periods train --variant "setups.min_stop_atr=1.2;session.entry_end=15:00"
python tools/eng_buckets.py --params v001 [--by setup]    # 每个指标按分位数看期望（默认 train、去掉风控限制）
python tools/eng_reconcile.py --params v002 --since 2026-12-04 [--until ...]
                                                          # → reports/reconcile/<params>_<since>.html；信号必须全部“一致”
powershell -File tools/start_engine_live.ps1 -Params v001 [-Dry]   # 手动启动，同时清除 STOPPED 标记
powershell -File tools/stop_engine_live.ps1                       # 停止并写 logs/engine/STOPPED，看门狗不再拉起
python tools/eng_notify.py --test                                 # 测试推送通道
```

改策略的流程：复制 `v001.json` → `v002.json`（写 `parent` 和 `note`，只列改动的键）→ `eng_compare.py v001 v002 --period train` 和 `--period validate` → 两段都不是 `worse`、验证段是 `better` 才采纳 → 在 `PROGRESS.md` 实验记录登记 → 用 `start_engine_live.ps1 -Params v002` 重启实盘。

### 3.3 核心类型（`core/types.py`，dataclass, frozen）

- `Bar(ts_utc_ms, open, high, low, close, tick_volume, spread_points)`
- `Zone(id, kind, side, low, high, score, created_ts, expires_ts, sources: tuple[str,...])`
  - `kind ∈ {swing_high, swing_low, prior_day_high, prior_day_low, range_top, range_bottom, ema_band, breakout_level, mm_target}`
  - `side ∈ {support, resistance}`
  - `id` = 稳定哈希（kind + 价格按 0.25 ATR 量化 + created_ts），保证同参数重跑 id 不变
- `Setup(id, type, side, zone_id, state, armed_ts, params_ref, trigger: Trigger|None)`
  - `state ∈ {armed, touched, triggered, filled, expired, invalidated}`
- `Signal(setup_id, ts, side, entry_type, entry, stop, tp_remote, tp1, expires_ts, features_snapshot: dict)`
  - `entry_type ∈ {stop, limit, market}`
- `Trade(trade_id, setup_id, setup_type, side, entry_ts, entry, stop, exit_ts, exit_price, r_multiple, mae_r, mfe_r, costs, exit_reason, regime, llm_flags, params_version)`

### 3.4 配置与版本

- `params/vNNN.json` 结构：`{"version":"v001","parent":null,"note":"...","features":{...},"regime":{...},"zones":{...},"setups":{"trend_pullback":{...},...},"exec":{...},"risk":{...},"llm":{"context":"off|cached|live","veto":"off|cached|live","prompt_version":"..."}}`
- 回测产物记录 `params_version` + 参数文件 sha256 + git commit（脏树也记 `dirty=true`）。
- **改一个参数 = 复制成新版本 + 写 note + `parent` 指向旧版本**，然后跑 compare。

---

## 4. 程序侧规格（v001 初始定义，可在后续版本调）

所有阈值都进 `params`，下面是默认值。

### 4.1 features

- `atr14`（Wilder）、`ema20`、`bar_range`、`body_ratio = |c-o|/range`、`close_pos = (c-l)/range`。
- 信号棒（多）：阳线，`close_pos ≥ 0.67`，`body_ratio ≥ 0.4`，`range ≥ 0.6 × median_range(14)`；空头对称。
- 摆动点：左右各 `swing_n=3` 根；**确认时刻 = 枢轴 bar 之后第 3 根收盘**，在此之前不可见。
- H/L 计数、铁丝网（重叠率+十字星占比）、通道拟合、尖峰：从旧 `pa_agent/ai/market_features.py`、`cycle_features.py`、`spike_detection.py` 移植，逐个补无未来函数测试。
- **无未来函数性质测试**（每个 feature 必须有）：对任意 k，`f(bars[:k])[-1] == f(bars)[k-1]`。

### 4.2 regime（程序基线）

输出 `Regime(label, always_in, confidence)`，`label ∈ {spike_up, spike_down, trend_up, trend_down, range, transition}`。
v001 规则：
- `spike_*`：最近 3–5 根连续同向趋势棒，累计幅度 ≥ 2.5 ATR，重叠率低。
- `trend_*`：EMA20 斜率（10 根）同向且 ≥ 0.15 ATR/根，收盘在 EMA 同侧比例 ≥ 70%（20 根），摆动结构 HH/HL 或 LL/LH ≥ 2 组。
- `range`：20 根区间高度 ≤ 4 ATR 且穿越 EMA 次数 ≥ 4，或铁丝网分数高。
- 其余：`transition`。
- `always_in`：近 20 根按 EMA 侧+摆动结构投票，`long|short|flat`。

### 4.3 zones

- 候选来源：确认的摆动高低点（近 60 根）、前一交易日高低（按 UTC 日或券商日，参数化）、20/60 根区间上下沿、EMA20 ± 0.3 ATR 带、突破点、测量目标。
- 宽度：`max(0.3 ATR, 原生宽度)`；重叠区域合并，`sources` 累积。
- 打分：触及次数、新近度、多来源重合、距当前价（ATR 单位）。保留每侧前 `max_zones_per_side=4`。

### 4.4 setups（v001 四种）

每种都是状态机：`armed → touched → triggered → (filled | expired | invalidated)`。

| setup | 允许的 regime | 待命条件 | 触发 | 入场 | 止损 | 失效 / 过期 |
|---|---|---|---|---|---|---|
| `trend_pullback` (H2/L2) | trend_*, spike_* 之后 | always_in 同向，价格回到 EMA 带或同向摆动区 | H2/L2 计数完成且出现合格信号棒 | 信号棒外 1 tick 挂 stop，有效 `entry_valid_bars=2` | 信号棒另一端与回调极值取更远者，下限 `0.5 ATR` | 收盘越过回调起点反向摆动点；armed 超过 `armed_max_bars=12` |
| `range_fade` | range | 价格进入区间上/下沿区域 | 反向合格信号棒 | stop（默认）或 limit（参数 `entry_mode`，用于对比实验） | 区域外缘 + 0.2 ATR | 收盘在区域外 > 0.3 ATR |
| `failed_breakout` | range, transition | 有效区域 | 突破区域 ≥ 0.2 ATR 后 ≤ 2 根内收回区域内 | 收回棒外 1 tick stop | 突破极值外 0.1 ATR | 再次收盘在突破侧 |
| `breakout_retest` | trend_*, transition | 强突破：实体 ≥ 1 ATR 收在区域外 | 回踩区域不收回，出现顺向信号棒 | stop | 回踩极值外，下限 0.5 ATR | 收盘回到区域内 |

止盈（所有 setup，可按 setup 覆盖）：`tp1 = 1R` 平半仓 + 保本；剩余追踪（摆动点或 ATR 吊灯，二选一参数化）；券商远端 `tp_remote = 3R`。

### 4.5 risk

- 每单风险 `risk_pct=1.0%`（新系统初始降档，跑稳再调）。
- 总敞口上限 `max_total_risk_pct=3%`，日亏 `max_daily_loss_pct=4%`，连亏 `max_consecutive_losses=4` 当日停。
- 最小手数超标比 `max_risk_overshoot_ratio=1.5`。
- 同时持仓/挂单：同方向同区域只允许一个。

### 4.6 成本模型（`exec/costs.py`）

- 点差：用 bar 的 `spread_points × point`（MT5 rates 自带）；缺失时用参数 `default_spread`。
- stop 入场滑点：`slippage_atr=0.02`（参数）。
- 隔夜费：v001 忽略（旧系统 21:00 平仓），在报告里标注。

---

## 5. 回测与「改了指标能知道好坏」

### 5.1 数据

- 用 MT5 `copy_rates_range` 拉 XAUUSD M15、H1 至少 2 年，M1 尽可能长（用于 bar 内判定）。
- 数据质量检查：重复、乱序、非周末缺口、spread 异常，输出 `data_quality.json`。

### 5.2 时段切分（固定，写死在 `backtest/registry.py`）

- `train`：最早 → 倒数第 7 个月
- `validate`：倒数第 6 → 第 3 个月
- `holdout`：最近 2 个月 —— **只在 P7 前跑一次**，跑过后在 `PROGRESS.md` 记录，之后再动参数必须向前滚动整个切分。

### 5.3 报告（`report.md` + `summary.json`）

- 总体：交易数、胜率、平均 R、期望 R（扣成本）、PF、最大回撤（R）、每周交易数、平均持仓根数。
- 分组：按 setup、regime、side、时段（亚/欧/美）、星期。
- 分布：MAE/MFE（R 单位）、入场后 N 根的价格路径均值。
- 每笔交易保留 `features_snapshot`，方便事后按任意指标分桶。

### 5.4 对比（`tools/eng_compare.py A B`）

- 对同一时段两个版本，输出每个指标的差值，并对「期望 R」做 **bootstrap 95% 置信区间**（按交易重采样，10000 次；另按周块重采样一次防自相关）。
- 结论三档：`better`（CI 下限 > 0）、`worse`（CI 上限 < 0）、`inconclusive`。交易数 < 100 时强制 `inconclusive`。
- 同时列出「A 有 B 无」「B 有 A 无」的交易，说明差异来自哪里。

### 5.5 单参数扫描与消融

- `eng_sweep.py --param setups.trend_pullback.entry_valid_bars --values 1,2,3`：在 train 上扫，在 validate 上看是否保持。
- `eng_ablation.py`：逐个关掉过滤条件/setup，报告每个组件的边际贡献。

### 5.6 实验登记

- 每次回测追加一行到 `reports/backtest/registry.jsonl`：`run_id, params_version, sha, period, n_trades, expectancy, llm_mode, git_commit, ts`。
- `PROGRESS.md` 的「实验记录」只记被采纳/否决的结论和理由。
- 报告里显示**该时段已跑过的实验次数**，提醒多重比较风险。

---

## 6. LLM 侧规格（可选组件，默认 off）

### 6.1 原则

- 只回答程序难以稳定判定的「质量/背景」问题；输出是封闭枚举，**无价格**。
- 所有调用结果按键缓存到 `data/llm_cache.sqlite`：
  - context：`(symbol, tf, bar_ts_utc_ms, prompt_version, model)`
  - veto：`(signal_id, prompt_version, model)`；`signal_id` 由 setup 类型 + zone id + 触发 bar 时间生成，参数小改时尽量稳定。
- 回测模式：`off`（不用）/ `cached`（只用缓存，缺失视为未调用并统计覆盖率）/ `live`（缺失就调用并写缓存）。
- 实盘超时（默认 20 s）或失败 → 按 `off` 处理并记录，绝不阻塞程序信号以外的风控与持仓管理。

### 6.2 context（每小时或 regime 变化时调用一次）

输入：程序 regime、最近 60 根 K 线精简表（OHLC + 程序标注）、当前候选 zone 表（只给 id/kind/距离 ATR，不让它报价）。
输出 JSON：

```json
{
  "regime_llm": "spike_up|spike_down|trend_up|trend_down|range|transition",
  "bias": "long|short|both|none",
  "pattern_flags": ["wedge_top","wedge_bottom","final_flag","mtr_top","mtr_bottom","climax","none"],
  "setup_allow": {"trend_pullback": true, "range_fade": false, "failed_breakout": true, "breakout_retest": true},
  "zone_quality": {"<zone_id>": 0}
}
```

`zone_quality` 取 0–3。程序用法由 params 决定，例如 `llm.context.use = ["setup_allow","bias"]`，这样 LLM 每个字段的作用都能单独消融。

### 6.3 veto（只在程序触发时调用）

输出：`{"verdict":"allow|veto","reason":"against_strong_trend|climax_exhaustion|inside_barbwire|poor_signal_bar|news_risk|other"}`。

### 6.4 衡量 LLM 价值

同一时段跑三组：`llm=off`、`context=cached`、`context+veto=cached`，用 §5.4 对比。只有 `better` 才在实盘打开对应字段。

---

## 7. 实盘（P7）

- 单进程 `tools/eng_live.py`：K 线收盘调 `on_bar_close`，tick 循环调 `on_price`；状态（setups、挂单、持仓、风控计数）存 `data/engine_state.sqlite`，重启后恢复并与券商对账（以券商为准）。
- magic 段：`20270000–20270099`，与旧系统 `202604xx` 不冲突。
- 下单：stop/limit 挂单都带 `ORDER_TIME_SPECIFIED` 到期；全部带 SL 和远端 TP。
- 每日对账 `eng_reconcile.py`：用当天实盘 K 线重跑回测，比较信号、挂单、成交，差异 > 0 即告警（实盘与回测应完全一致，除滑点）。
- 健康：每 30 秒写 `logs/engine/health.json`；看门狗发现进程不在或 health 超过 300 秒没更新就重启并告警。

### 7.1 告警规则（`pa_engine/notify/alerts.py`）

Token 顺序：环境变量 `PA_ENGINE_PUSHPLUS_TOKEN` → `PUSHPLUS_TOKEN` → `config/settings.json` 的 `pushplus` 段（enabled 时）。同一 key 默认 30 分钟内只发一次；P1/P2 每天最多 80 条，P0 不限。

| 级别 | 事件 | 来源 |
|---|---|---|
| P0 | 下单 / 改止损 / 平仓失败 | `order_send ok=false` |
| P0 | 连续报错 ≥ 3 次（含 MT5 未连上交易服务器），持续则每 30 分钟一次 | runner |
| P0 | 进程不在或卡住，看门狗已重启 | `start_engine_live.ps1 -Watchdog` |
| P0 | 本 magic 段出现引擎不认识的持仓；持仓无止损 | `unmanaged` / `no_sl` |
| P0 | 风控暂停开仓（日亏上限、连亏上限），12 小时一次 | `blocked` |
| P0 | TP1 后算不出保本价；平仓查不到成交记录 | `tp1` / `closed_untracked` |
| P1 | 成交、TP1 移保本、平仓（R、金额、当日累计 R）、启动、从报错恢复 | broker / runner |
| P2 | 日报：`flat_at` 后 10 分钟，当日 K 线数、挂单、成交、平仓、R 合计、分 setup、撤单原因、净值；无 K 线的日子不发 | runner |

不推送：挂单、撤单、到期、`max_concurrent` / `total_risk_limit` 拦截（每天很多次，属于正常流程，看日报）。
- 先以 `mode=paper`（只记录不下单）跑 ≥ 1 周对账无差异，再在模拟盘真实下单。

---

## 8. 阶段与验收

| 阶段 | 内容 | 验收门槛 |
|---|---|---|
| P0 | 规格、骨架、类型、配置加载、测试框架 | `pytest tests/engine -q` 通过；`params/v001.json` 能加载并校验 |
| P1 | 历史数据下载、UTC 归一、质量检查 | M15 ≥ 2 年；`data_quality.json` 无非周末缺口；时区测试通过 |
| P2 | features 移植与无未来函数测试 | 每个 feature 有性质测试 |
| P3 | regime + zones | 单元测试；在样例时段输出可视化快照（可选） |
| P4 | setups 状态机 + SimBroker + position_manager + 成本 | 手工构造的 K 线序列覆盖每个状态转移；同 bar 冲突按最坏情况 |
| P5 | 回测 runner、报告、compare、sweep、ablation、registry | 跑出 `v001` 在 train/validate 的基线报告并记入 PROGRESS |
| P6 | LLM context/veto + 缓存 + 三组对比 | 缓存命中可重放；三组对比报告入库 |
| P7 | 实盘 runner、MT5Broker、状态恢复、对账、健康 | paper 模式 ≥ 1 周对账零差异；然后模拟盘下单 |
| P8 | 切换与清理 | 新系统模拟盘 ≥ 4 周或 ≥ 50 笔且未触发风控异常；停旧 lanes，归档 `pa_agent` 交易链路 |

---

## 9. 与旧系统共存

- 旧系统（`pa_agent/`，lanes `no_htf`+`no_cap`，magic 20260411/12）继续在模拟盘跑到 P8，**不再加功能，只修致命问题**。
- 新系统 P7 前不连 MT5 下单；P7 起用独立 magic 段，风控只看自己的 magic 段，但总敞口检查要把旧系统持仓也算进去（读所有 PA magic）。
- 计划任务：旧的 `PA_Agent_Quiet_Start/Stop`、`PA_Agent_HourlyHealth_v2` 保持；新系统 P7 时另建 `PA_Engine_*` 任务。

---

## 10. 开放决策（已选默认值，可改）

| 决策 | 默认 | 备选 |
|---|---|---|
| 新系统每单风险 | 1% | 2%（与旧系统一致） |
| 前一交易日划分 | 券商日（服务器时间 00:00） | UTC 日 |
| 追踪方式 | 摆动点 | ATR 吊灯 |
| LLM 首选模型 | 沿用旧系统可用的 deepseek flash | 任意 OpenAI 兼容模型 |
| 是否保留 21:00 平仓 | 保留（避开隔夜费） | 允许持仓过夜并计入隔夜费 |
