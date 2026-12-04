# 重建进度（配合 PLAN.md 使用）

状态：`todo` / `doing` / `done` / `blocked`。接手时从上往下找第一个依赖都已 `done` 的 `todo`。
完成一项时填「产出」和「验证命令」，并把实际偏离规格的地方写进「决策日志」。
实际目录以 PLAN.md §3.2 为准（比最初规划更扁平：regime 并入 features，setups 合并为 library.py）。

## 当前状态（2026-12-04）

- 回测框架、四个 setup、实盘 MT5 适配器、LLM 否决层、对账工具全部可用；`pytest tests/engine -q` 24 项通过。
- 新引擎模拟盘实盘跑 `v005`（= v004 + LLM live context/tp1，**未**启用事件日跳过；模型 `aggregate/deepseek-v4-1-flash`，密钥在 `.env`），magic 20270001–20270004。看门狗 `PA_Engine_Live_Watchdog` 每 10 分钟经 `wscript` 静默调用（无 cmd 黑框）；重装：`tools/register_engine_watchdog.ps1 -Params v005`。事件日跳过仅回测评估，未上实盘。对账：`eng_reconcile.py --params v005 --since 2026-12-04`。
- 旧系统（`pa_agent`，magic 2026041x）已于 2026-12-04 停止：进程已停，计划任务 PA_Agent_HourlyHealth_v2 / PA_Agent_Quiet_Start / PA_Agent_Quiet_Stop 已禁用，账户上无旧挂单和持仓。
- PushPlus 告警已接入（规则见 PLAN.md §7.1，发送记录 `logs/engine/notify.jsonl`）。
- v001 基线为小幅负期望；v002（止损下限 1.2 ATR、北京 09-15 点开仓、不逆 always-in）train 显著更好、validate 同向但不显著（见实验记录）。
- 指标分桶工具 `tools/eng_buckets.py`：每个指标按分位数看期望，改指标前后各跑一次就知道好坏。
- 每次回测自动生成 `report.html`（金额口径：手数、风险金额、净值曲线、回撤、月度、逐笔明细）；对账页 `eng_reconcile.py` 生成 `reports/reconcile/*.html`。
- v002 金额口径（初始 2700、1% 复利）：train +37.7% 但最大回撤 38.8%，利润几乎全部来自 2024-03..2024-12，之后 18 个月净回吐约 2000；validate +5.6%、回撤 11.9%。v001 train 为 -75.5%。

## 任务表

| ID | 阶段 | 任务 | 依赖 | 状态 | 产出 | 验证命令 |
|---|---|---|---|---|---|---|
| T00 | P0 | PLAN.md / PROGRESS.md | - | done | docs/rebuild/ | - |
| T01 | P0 | `pa_engine/` 骨架、`tests/engine/`、pyproject 加 `pa_engine*`、gitignore 运行数据 | T00 | done | pa_engine/ | `pytest tests/engine -q` |
| T02 | P0 | core/types.py、core/ids.py | T01 | done | | 同上 |
| T03 | P0 | config.py + params/v001.json（extra=forbid、sha、点路径覆盖） | T01 | done | | test_engine_misc.py |
| T10 | P1 | data/mt5_history.py + server_time.py（UTC 换算，tick 校验） | T02 | done | data/history/*.parquet | test_server_offset_rule |
| T11 | P1 | data/store.py | T10 | done | | |
| T12 | P1 | data/quality.py + tools/eng_fetch_history.py + splits.json | T11 | done | data_quality.json | `python tools/eng_fetch_history.py` |
| T20 | P2 | features：atr ema 信号棒 摆动点（确认滞后） | T11 | done | features/compute.py | test_features.py |
| T21 | P2 | features：H/L 计数、区间/铁丝网、尖峰、always_in、前日高低 | T20 | done | 同上 | test_no_lookahead_every_feature |
| T22 | P2 | 批量特征与增量一致性 | T21 | done | 前缀重算 == 全量（无未来函数测试即此项） | 同上 |
| T30 | P3 | regime（在 compute.py 内） | T22 | done | | |
| T31 | P3 | zones/build.py（稳定 id、born_idx） | T22 | done | | test_zones_no_lookahead |
| T40 | P4 | setups/base.py + trend_pullback | T30,T31 | done | setups/library.py | |
| T41 | P4 | range_fade、failed_breakout、breakout_retest | T40 | done | | |
| T42 | P4 | exec/sim_broker.py（点差、滑点、跳空、最坏顺序、M1） | T02 | done | | test_sim_broker.py |
| T43 | P4 | exec/rules.py（保本、追踪） | T42 | done | | |
| T44 | P4 | risk/guard.py + risk/sizing.py | T42 | done | | test_guard_limits, test_split_lots |
| T45 | P4 | engine/core.py | T41,T43,T44 | done | | test_backtest_runs_end_to_end |
| T50 | P5 | backtest/runner.py + tools/eng_backtest.py | T45,T12 | done | 2.4 年 M15 约 11 s | |
| T51 | P5 | report.py + registry.py | T50 | done | | |
| T52 | P5 | compare.py + tools/eng_compare.py | T51 | done | | test_compare_verdicts |
| T53 | P5 | tools/eng_sweep.py（单参数扫描 + --ablation） | T51 | done | | |
| T54 | P5 | v001 基线 train + validate | T52 | done | 见实验记录 | |
| T60 | P6 | llm/veto.py（缓存、off/cached/live、OpenAI 兼容，环境变量取密钥） | T45 | done | | test_llm_veto.py |
| T61 | P6 | llm context（每小时背景判断）+ tp1 钩子 | T60 | done | llm/{context,tp1,bundle}.py；prompt v2；day_type 缓存 | test_llm_veto.py |
| T62 | P6 | 在 validate 段以 live 填缓存，跑 off / veto / context / tp1 / all 对比 | T60,T54 | done | Jet Hub deepseek-v4.1-flash 流式填缓存：veto 336、context 81、tp1 79；见实验记录 | `eng_llm_fill.py` + cached compare |
| T70 | P7 | exec/mt5_broker.py | T45 | done | 模拟盘实测：挂单两条腿+到期+撤单；市价两条腿+成交识别+平仓结算 R | |
| T71 | P7 | engine/state_store.py | T45 | done | | |
| T72 | P7 | live/runner.py + tools/eng_live.py + start/stop 脚本 + 看门狗任务 | T70,T71 | done | 模拟盘运行中 | logs/engine/health.json |
| T73 | P7 | tools/eng_reconcile.py | T72 | done | | `python tools/eng_reconcile.py --since <日期>` |
| T74 | P7 | 实盘跑满 1 周后对账零差异 | T73 | todo | | |
| T75 | P7 | 引擎总敞口检查纳入旧系统持仓（或停旧系统） | T72 | done | 旧系统已停、任务禁用 | `Get-ScheduledTask PA_Agent_*` 均 Disabled |
| T76 | P7 | PushPlus 告警（health 异常、对账不一致） | T72 | done | pa_engine/notify/、tools/eng_notify.py、看门狗 -Watchdog | `python tools/eng_notify.py --test`；对账不一致告警留到 T74 |
| T77 | P5 | 把终端 maxbars 调大并重新拉 M1，扩大 M1 覆盖（目前只有最近约 3.5 个月） | T12 | todo | 需要在 MT5 选项里改「图表最大柱数」 | |
| T80 | P8 | 切换：停旧 lanes、归档 pa_agent 交易链路 | T74 | todo | | |
| E01 | 实验 | regime 校准：range 占 53% 的 K 线、承接 80% 交易，trend 仅约 9% | T54 | todo | 改 regime 阈值 → v002，看 by_regime 与 regime_share | |
| E02 | 实验 | trend_pullback 只有 30 笔/2.4 年：放宽 H2 条件或 EMA 触碰 | T54 | todo | | |
| E03 | 实验 | 时段：当前只在北京 07:00–20:30 开仓（不含纽约盘） | T54 | done | v002 改为 09:00-15:00 | sweep_20261204-155807 |
| E04 | 实验 | 止损下限、always-in 过滤 | T54 | done | v002 | `eng_compare.py v001 v002 --period train` |
| E05 | 实验 | 成本敏感度：滑点 0.02 → 0.05 ATR 时 v002 期望 +0.033 → +0.003R | T54 | done | 后续候选都要在 0.05 下复测 | sweep_20261204-164601 |
| E06 | 实验 | TP1 后管理、入场类型开关、方向过滤、止损下限“太近就不做” | T54 | done | v003 候选（train better、validate inconclusive），不上线 | compare_20261204-165245 / -165258 |
| E08 | 实验 | v004（TP1 后跟随 50%）训练段 M1 精度复测：终端 maxbars=100000 只够约 10 周 M1，tick 历史也取不到；需在 MT5 选项把「图表最大柱数」改为不限并重启终端后重拉 M1（同 T77） | T77 | todo | | |
| E07 | 实验 | 真实滑点：模拟盘成交滑点全为 0，需要真实账户或更多成交数据校准 `costs.slippage_atr` | | todo | | |

## 实验记录

| 日期 | params 版本 | 时段 | 交易数 | 期望 R | R/周 | 对比结论 | 采纳 | 说明 |
|---|---|---|---|---|---|---|---|---|
| 2026-12-04 | v001 | train 2024-03..2026-07 | 4071 | -0.024 | -0.80 | 基线 | - | 33 笔/周；range_fade 2326 笔约打平，breakout_retest/trend_pullback 为负；M1 覆盖 0% |
| 2026-12-04 | v001 | validate 2026-07..2026-11 | 607 | -0.055 | -1.90 | 基线 | - | |
| 2026-12-04 | v001 分桶 | train（无风控限制，5559 笔） | 5559 | -0.022 | | `eng_buckets.py` | - | 止损 <1.14 ATR 档 -0.081；北京 09-15 点为正、15-20 点 -0.07；逆 always-in -0.052 / 中性 -0.037 / 顺 +0.011；多 +0.019 空 -0.067（金价单边上涨，不据此做过滤） |
| 2026-12-04 | v001 单因子 13 个 | train | | | | sweep_20261204-155807 | - | better：min_stop_atr=1.0（+0.33 R/周）、1.2（+0.41）、开仓 09:00-15:00（+0.95）；出场参数（tp1_r、tp_remote_r、tp1_frac）全部 inconclusive |
| 2026-12-04 | v001 组合 6 个 | train | | | | sweep_20261204-155907 | - | 止损 1.2 + 09-15 + 不逆 always-in 最好（+1.26 R/周）；再加 tp1_r=1.5 或关 breakout_retest 增益很小，不加 |
| 2026-12-04 | v002 | train | 1694 | +0.033 | +0.46 | v001 | **better** [+0.25, +2.25] | 去掉的 2665 笔合计 -148R |
| 2026-12-04 | v002 | validate | 275 | +0.021 | +0.33 | v001 | inconclusive [-0.64, +4.87] | 方向一致、两段都为正，但验证段只有 18 周，按规则不算通过 |
| 2026-12-04 | v002 + TP1 前保本 11 个 | train | | | | sweep_20261204-163134 | 不采纳 | 基线 0.459 R/周。走到 TP1 的 20% 保本 -0.13（worse）、30% -0.08、50% +0.15、80% +0.33；旧系统规则（80% 锁 +0.3R）+0.22、金额 +8.3%（基线 +37.7%）；按 R 0.5/0.75 与按进度 50%/80% 几乎相同；按 ATR 0.5/1.0/1.5 为 -0.01/+0.25/+0.48。越早保本越差，最好的 1.5 ATR 只与不保本持平。原因：入场后先回踩再走的单被保本扫掉，胜率从 51% 掉到 25~46%；回撤只有 80% 一档从 38.8% 降到 35.8%。没有跑 validate |
| 2026-12-04 | v002 成本 | train | 1694 | | | sweep_20261204-164601 | - | 滑点 0.05 ATR：+0.003R/笔、0.04 R/周（worse）；0.1 ATR：-0.045R/笔；点差 0.2→0.4 几乎无影响。模拟盘 26 笔止损、26 笔限价成交滑点都是 0，无法用来校准 |
| 2026-12-04 | v002 出场 18 个 | train | | | | sweep_20261204-164601 / -164945 | - | TP1 平仓比例越小越好：0.4 +0.08、0.3 +0.16、0.25 +0.20、0.2 +0.24、0.1 +0.32 R/周（都 better），0.7 worse，0（不分批）+0.41 但 inconclusive。TP1 后止损放 -0.3/-0.5R、+0.2R、不保本、不追踪、ATR 追踪、远端 2/2.5/4R 全部 inconclusive |
| 2026-12-04 | v002 入场/过滤 9 个 | train | | | | sweep_20261204-164601 / -164945 | - | 关 trend_pullback +0.05（better）；关 breakout_retest、failed_breakout 只做 range、range_fade/failed_breakout 只做顺 always-in、止损下限太近就不做（1.0/1.2/1.5 ATR）、下限 1.5 全部 inconclusive |
| 2026-12-04 | v003 | train | 1682 | +0.055 | +0.75 | v002 | **better** [+0.06, +0.53] | = v002 + TP1 平 20% + 关 trend_pullback。金额 +78.3%（v002 +37.7%），回撤 40.3%；滑点 0.05 时 +6.6%（v002 -8.6%） |
| 2026-12-04 | v003 + 跟随抬升止损 16 个 | train（仅 M15） | | | | sweep_20261204-170834 | 不采纳 TP1 前 | 基线 0.75 R/周。用户方案（走到 TP1 的 20% 保本、止损跟在最高点下 20%；TP1 后跟在下 50%）-0.40（worse [-1.95, -0.36]）；TP1 前所有触发/间距组合 worse 或接近 worse（最好 50%/50% 0.15）；TP1 后跟随 0.3/0.5/0.8/1.0/1.5 为 0.60/0.66/0.76/0.72/0.72，都 inconclusive |
| 2026-12-04 | 同上 M1 复核 | 2026-08-26..11-01（有 M1，167 笔） | | | | | | 现状 +0.19 R/周（M15 算 +0.03）；用户方案 -0.45（M15 -0.23），胜率 53%→73% 但盈亏比 0.87→0.32，止损单仍是 -1R、赚的单被压成 +0.1~0.3R；TP1 前 50%/50% +0.15、金额 +2.7%；**TP1 后跟随 50% +1.03、回撤 13.5%→6.8%、金额 +6.8%（现状 -1.0%）**。M15 对跟随止损偏悲观（同根 K 线内抬升的止损要下一根才生效），对 TP1 后跟随低估最多。样本只有 10 周 → 建 v004 候选，未验证 |
| 2026-12-04 | v003 + 保护止损 + 洗出后重挂 24 个 | train（仅 M15） | | | | sweep_20261204-172232 | 不采纳 | 保护组合：用户方案 U（20%/20% + TP1 后 50%）、20%/50%、30%/30%、C（50%/50%），各 × 重挂改善 0.1/0.2/0.3R、最多 1/2 次、有效 2/4 根；另加 50% 只保本、v004 + TP1 后出局也重挂。除 v004+TP1 后重挂（0.55，inconclusive）外全部 worse，且都比同样保护不重挂更差：U -0.40 → -0.69~-0.87，C +0.15 → -0.18~+0.03 |
| 2026-12-04 | 重挂分项 + 复核 | train / 滑点 0.05 / 2026-08-26..11-01 M1 与 M15 | | | | | | 重挂单本身负期望：U+重挂 0.2R 399 笔、胜率 47%、平均 -0.10R、合计 -39R（M1 窗口 56 笔 -0.07R）；C+重挂 0.1R 244 笔、平均 -0.09R（M1 窗口 36 笔 -0.20R）；v004+TP1 后重挂 train 74 笔 -0.19R / -13.8R，M1 窗口 10 笔 +0.67R（样本太小）。金额：U+重挂 train -60%，C+重挂 -9%，v003 +78%，v004 +78%。洗出后回到更好价位时，更常见的是行情转弱继续打到原止损 |
| 2026-12-04 | v003 | validate | 275 | +0.016 | +0.25 | v002 | inconclusive [-0.67, +0.57] | R 口径略低于 v002（+0.33）。金额两者相同（+5.6%）：验证段止损更宽，2700 账户每单只有 0.02 手，TP1 只能平最小手 0.01 = 50%，配置 20% 落不到实盘 |
| 2026-12-04 | v004 | validate | 278 | +0.003 | +0.05 | - | 基线（LLM off） | 金额 +0.22%、回撤 10.0%（2700 / 1:100） |
| 2026-12-04 | v004+veto cached | validate | 201 | -0.022 | -0.26 | v004 | inconclusive [-1.22, +0.75] | 砍掉 95 笔（合计 +2.3R）又加回 18 笔（-3.1R）；金额 -3.35%。点估计更差，不采纳 |
| 2026-12-04 | v004+tp1 cached | validate | 278 | +0.008 | +0.13 | v004 | **better** [+0.01, +0.16] | 同信号 278 笔，合计 R 0.92→2.31（只改 TP1 后 hold/tighten）；金额 +1.00%、回撤 9.9%。**仅 validate 一次、未经 train 选型**，暂不上线 |
| 2026-12-04 | v004+context cached | validate | 226 | +0.035 | +0.45 | v004 | inconclusive [-0.40, +1.21] | 滤掉 52 笔合计 -7.0R；金额 +10.1%、回撤 8.9%。点估计好看但 CI 含 0 |
| 2026-12-04 | v004+all (veto+context+tp1) | validate | 149 | +0.029 | +0.25 | v004 | inconclusive [-0.85, +1.21] | 金额 +3.8%；veto 拖累抵消了 context/tp1 的一部分收益 |

## 决策日志

| 日期 | 决策 | 理由 |
|---|---|---|
| 2026-12-04 | 新包 `pa_engine/`，不 import `pa_agent` | 不背历史包袱；旧系统并行运行到 P8 |
| 2026-12-04 | LLM 不输出任何价格/订单参数，只输出枚举，默认 off | 职责边界清晰；LLM 价值单独可测 |
| 2026-12-04 | 新系统初始每单 1%、总敞口 3%、日亏 4% | 新策略未经验证，先降档 |
| 2026-12-04 | ~~TP1 用两张券商单实现~~ → 改为一张单：SL + 远端 TP 挂券商，到 TP1 由引擎对同一张单部分平仓再移保本 | 用户要求一单不拆两单；进程掉线时仍有止损和远端止盈保护，只是 TP1 部分平仓会延后。手数不够拆时在超标上限内补到 2×最小手数，否则不拆、到 TP1 只移保本 |
| 2026-12-04 | 模拟盘切到 v002，尽管 validate 只是同向不显著 | 用户决定；模拟盘无资金风险，前向数据作为额外样本外检验。v002 期望仅约 +0.02~0.03R/笔，不能当作已验证策略 |
| 2026-12-04 | 新增 `setups.<name>.always_in`（any / not_against / with），默认 any | 分桶显示逆 always-in 方向的信号期望最差；做成参数，v001 行为不变 |
| 2026-12-04 | 信号过期按时间而非 K 线下标 | 实盘每根 K 线重取窗口，下标会漂移 |
| 2026-12-04 | 跳过 paper 模式，直接在模拟盘真实下单（保留 `--dry`） | 用户确认是模拟盘；真实成交才能检验对账 |
| 2026-12-04 | M15 密集历史从 2024-03 起；切分 train 2024-03..2026-07 / validate 2026-07..2026-11 / holdout 2026-11..now | 券商只保留约 2.75 年完整 M15 |
| 2026-12-04 | 回测风控以 R 计（1R = risk_pct），实盘手数另算 | 回测结果与账户规模无关；最小手数问题只在实盘处理 |
| 2026-12-04 | 新增 `exits.pre_be`（off / progress / r / atr / price）+ `pre_be_trigger` + `pre_be_lock_r`，默认 off；回测与实盘共用 `rules.pre_be_sl` | 训练段所有档位都不优于不保本，v002 保持 off；保留参数便于以后在其他入场组合上复测。回测里触发后的新止损从下一根子 K 线才生效（同根先碰止损按止损算） |
| 2026-12-04 | 模拟盘切到 v003（看门狗任务同步改为 -Params v003） | 用户决定。验证段不显著且 R 口径方向相反，不能当作已验证；金额口径在当前账户规模下与 v002 相同（TP1 实际只能平最小手），实际差别主要是关掉 trend_pullback。等账户到每单 ≥0.05 手再复测分批比例 |
| 2026-12-04 | 模拟盘切到 v004（看门狗改为 -Params v004） | 用户决定。v004 = v003 + TP1 后止损从锁住 50% 开始跟随抬升；训练段 M15 无法判断，M1 覆盖 10 周较好，不算已验证，用前向数据继续检验 |
| 2026-12-04 | 新增 `exits.pre_trail_gap` / `post_trail_gap` / `trail_min_step`（按入场→TP1 距离的比例，逐 tick 跟随抬升），默认 0 = 关；回测与实盘共用 `rules.ratchet_sl`；实盘改单前按 stops level 收紧，抬升不足 5% TP1 距离不改单，只在首次 TP1 前保护时推送 | 用户要求“赚一点就掉头”的保护；TP1 前版本在 M15 和 M1 上都变差，不启用；TP1 后版本作为 v004 候选 |
| 2026-12-04 | 新增 `reentry`（enabled / after_trail / offset_r / max_count / valid_bars），默认关闭；引擎在下一根收盘时按限价重挂（原成交价改善 offset_r×R、止损仍为结构止损、TP 按新入场重算），要求结构止损自出局后未被触及、在开仓时段内、风控未拦截、同 zone 无持仓；实盘平仓的 Trade.meta 带上信号 meta 以识别重挂次数 | 用户要求“被洗掉后情况没变就低一点再挂回来”。train 所有组合不优于不重挂，重挂单本身平均 -0.1R，保持关闭。实盘重挂队列在内存里，引擎重启会丢弃待重挂（只影响下一根 K 线） |
| 2026-12-04 | 新增 `setups.min_stop_action`（widen / skip），默认 widen | 测试“结构止损太近就不做”；train 不显著，v002/v003 保持 widen |
| 2026-12-04 | 金额模拟加入杠杆 1:100：保证金 = 手数 × 100 × 入场价 ÷ 杠杆，可用保证金不足则跳过 | 手数由止损风险决定，杠杆不改变单笔盈亏；v002 train 最高保证金占用 31.7% 净值、最低保证金比例 315%（爆仓线 20%），实际杠杆平均 7.8x、最高 31.7x，没有因保证金跳过的单 |
| 2026-12-04 | LLM 三路（veto / day_type context / tp1）先在 validate 填缓存对比；模拟盘继续 v004、LLM off | veto 点估计变差；tp1 在 validate 显著 better 但未经 train 选型；context 点估计好但不显著。按协议不因单次 validate 上线；下一步若继续做 LLM，先填 train 缓存再选型 |
| 2026-12-04 | 模拟盘切到 v005（看门狗 `-Params v005`）；LLM context+tp1 live，模型 aggregate/deepseek-v4-1-flash；看门狗增加 MT5 进程保活 | 用户决定上 context+tp1。失败时 fail-open（context 不过滤、tp1 保本）。Jet Hub 若 502 则等价于暂时无 LLM |
| 2026-12-04 | `session.skip_events` 已实现，但 **不上 v005 实盘**；先回测 | train：v004→+events 滤掉 252 笔合计 +26R，金额 +78%→+35%，inconclusive；validate：**worse** [-2.22,-0.07]，滤掉 33 笔 +19.6R，金额 +0.2%→-18.5%。样本里事件日偏赚，跳过不合理 |
