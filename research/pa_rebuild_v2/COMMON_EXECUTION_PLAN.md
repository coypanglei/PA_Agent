# 共同执行器比较的可实施方案

## 结论与交付边界

接受执行审计指出的旧新执行不公平。已有旧 v064 成交 R 与新 H2 成交 R 只能作各自执行路径的历史描述，不能据此判定候选质量优劣。

**目前不能从现有输出无偏恢复 v064 的全部事前候选。可以通过独立研究适配器，直接调用旧 setup 扫描器逐根生成全部主 setup 候选，保留筛选前后记录，再将可支持的 stop 候选送入同一个新执行器。这是 research 主 setup 消融实验，不能称生产策略 replica。**

完整生产 v064 还含账户风控、同区持仓抑制、挂单替换、依赖旧退出结果的 limit 重入与动态 sizing。改变执行和退出后，这些状态及未来候选集合都会改变。复用旧成交或旧已接纳集合会把旧执行选择带入比较。

本次仅静态读取代码、版本参数及既有审计，唯一新建本文。未读取 settings、秘密或 live 文件，未访问网络，未执行回测、数据重建或 pytest。版本参数属于仓库策略定义，读取了 [v064 参数](<D:/project/2026/PA_Agent/PA_Agent/config/engine/params/v064.json>)，未读取应用设置。下文是主代理后续可选择实施的方案，没有生成新绩效结果。

## 证据与精确调用入口

| 入口 | 已确认行为与限制 |
| --- | --- |
| [DataSet.load / features](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/backtest/api.py#L20-L40>) | 加载主周期与可选 M1，按 features 和 regime 参数缓存 compute_features。它没有候选输出接口。 |
| [backtest](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/backtest/api.py#L80-L103>) | filters=None 会 build_llm。save=False 只跳过报告与 registry 写入，不能当成无副作用或候选导出保证。 |
| [run_backtest](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/backtest/runner.py#L80-L136>) | 构造 SimBroker 和 Engine，每根先 process_bar(i)，再 on_bar_close。WARMUP_BARS=300。默认 keep_events=False，返回 trades、聚合 counts，无法返回每个完整候选。 |
| [Engine.on_bar_close 主候选路径](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/engine/core.py#L271-L323>) | session / event gate 后先处理重入，再 scan→同根 dedupe→顺序 filters 短路→stop cap→取消同 setup 同 side 旧挂单→同 zone 持仓抑制→_admit→place。 |
| [Ctx 与 make_signal](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/base.py#L13-L77>) | Ctx(bars, f, p)，make_signal 在已收盘 i 计算 tick rounding、止损 floor/cap、目标和 expiry。一些几何不合格条件直接返回 None。 |
| [scan](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/library.py#L198-L220>) | scan(Ctx(...), i) 返回 setup 层已通过参数开关、regime、always_in 和 make_signal 几何约束的列表，尚未经过 Engine filters 和账户风控。不能将该列表称为全部形态检测事件。 |
| [旧 baseline](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/baseline.py#L27-L47>) | 关闭三项 LLM，传 NoCache，save=False，但只导出 r.trades 和汇总，没有完整 pre-risk 候选账本。不可通过 trades 的 signal_ts/entry 重建未成交信号。 |
| [新 execute](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/execution.py#L9-L189>) | execute(f, signals, config, close_at_end=False, management_plan=None)，返回 trades、更新 status 的 signals、summary。只实现一个 position 和一个 pending stop，不支持 entry_type 或流式外部成交回调。 |
| [新 H2 入口](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/video_entries.py#L218-L261>) | annotate_attempts(frame, context=None, config=VideoEntryConfig(...)) 返回完整 attempts 候选与 events。取 trade_eligible 即 attempt_number==2，再保留结构无效候选及原因。run_video_entries 会直接执行，因此适配时优先取 annotate_attempts 的事前结果。 |

v064 明确关闭 trend_pullback 与 breakout_retest，启用 reentry，使用 money 风控和 always_in sizing。[版本定义](<D:/project/2026/PA_Agent/PA_Agent/config/engine/params/v064.json#L7-L108>)结合 [setup 默认值](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/config.py#L75-L113>)得到主 setup 为 range_fade 和 failed_breakout，主订单为 stop。parent 字段只是标签，[load_params](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/config.py#L494-L506>)直接 model_validate 当前 JSON，不递归合并 v063。实施时必须冻结解析后含默认值的完整参数。

## 哪一层的全部候选可以取得

1. **scan 原始主 setup 候选**可独立取得，不依赖成交。这里的 raw 指账户风控前，仍包含 setup 自带的 regime、always_in、止损 floor/cap，需在命名中写清。
2. **静态确定性过滤后的主 setup 候选**可取得。按原顺序逐个运行过滤器，在每个调用前后 deepcopy Signal，保存首个 veto。不得因后续未成交、成本拒绝、持仓冲突或过期删除候选。
3. **旧生产已接纳候选**不是适合公平比较的固定信号源。_admit 和同区持仓 gate 使用旧 broker 状态。若需要原引擎诊断，研究包装可以截获 engine.core.scan、过滤器、broker.quote/place/cancel，并复制完整 Signal，但必须保留原状态推进，需另行实施，且仍是旧执行政策条件下的集合。
4. **全部生产含重入候选**不能直接用新 execute 忠实复现。[on_trade_closed](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/engine/core.py#L146-L156>)依据旧退出原因排队，[重入构造](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/engine/core.py#L159-L210>)使用旧 fill、init_sl、exit_ts 生成 limit，且绕过常规 filters。固定退出可能根本不再触发原有重入条件。不能强行把 limit 改成 stop，也不能从成交表预先灌入重入。
5. **make_signal 返回 None 之前的检测事件**没有现成完整 API。若将其也定义为 rejected setup，需要额外包装 make_signal 或逐 scanner 的研究插桩，并标明检测层。首轮比较无需扩大到这一层。

推荐只做第 1、2 层，分别标为 legacy_v064_main_setup_raw_research 和 legacy_v064_main_setup_filtered_research，对照新 prospective H2。若原过滤 veto 的候选仍放进回放池，应作为 raw 组单独实验，不能混入 filtered 组。

## 字段、时钟与单位映射

| 旧字段或来源 | 新执行输入或研究 ledger | 精确语义 |
| --- | --- | --- |
| Signal.id | signal_id + evidence.legacy_id | 新 execute 强制 int(signal_id)，需确定性整型 surrogate，并另存旧字符串 id。加入源、bar、setup、side、序号以区分潜在 ID 冲突。 |
| 生成下标 i | bar=i，time=f.index[i] | f.index 为 UTC bar OPEN。候选在 i 收盘可知，循环在 i 底部挂单，首次可成交 i+1。不要把 ts close 映射成 bar=i+1 再产生额外一根延迟。 |
| Signal.ts | available_close | UTC epoch ms，等于 bars.ts[i]+tf_ms。assert 精确等式。不能直接拿新 signals.time 当旧 signal_ts。 |
| Signal.expires_ts | expiry_bar | 旧允许 fill 的 bar OPEN 必须严格小于 expires_ts。无缺口规则网格为 i+N，N=(expires_ts-ts)/tf_ms。通用写法 searchsorted(bars.ts, expires_ts, left)-1，再受研究区间截断并保留原 expiry。新执行允许 expiry_bar 当根成交。 |
| side | side | 原样 +1/-1。 |
| entry_type | ledger.entry_type | 只接纳 stop 进入当前 execute，其余记 unsupported，绝不静默转换。 |
| entry | entry | 主 setup 的 bid 几何突破价，原样作为新 bid trigger。长单旧执行按 ask 达到 entry 触发，新执行按 bid 达到 entry 再加 spread。二者行为不同，统一新 bid-trigger 是研究政策选择，需显式记录。 |
| stop | stop | 主 setup 结构 bid 价，原样映射。新执行在挂单时给 short stop 加当时 spread，因此不要预加一次。DowntrendWide 修改后的止损必须取 filter 后值。 |
| tp1 / tp_remote | evidence.legacy_tp1 / legacy_tp_remote | 固定共同退出实验只作证据存档，不从实际成交或最终 trades.target 取目标。 |
| 新共同固定目标 | target | 在候选收盘时由 entry、最终研究 stop、统一 K 倍几何风险计算 entry+side*K*abs(entry-stop)。K 在运行前冻结，两个来源一致。不能在 fill 或退出后重设目标。 |
| meta.features / zone_id / regime | evidence | 深拷贝完整来源，另存 filter 前后价格、veto、session、dedupe 决策。 |
| 新 H2 attempt_number、trade_eligible | evidence + ledger | 使用 annotate_attempts 的所有事前 H2，包括后续 rejected/ignored/expired/nonfilled。不得仅选 fill_bar 非空记录。 |
| 初始状态 | status=pending 等及 ledger 原始状态 | 新 status 会覆盖，原过滤状态、原始候选及每次状态转移必须另存。 |
| 旧 lots / risk_units | 不直接作为新 units | risk_units 是现金风险相对基准 R，[quote](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/exec/sim_broker.py#L68-L83>)中的 lots 才是手数。若新 units 定义为 lots，则 point_value=money_per_price_per_lot，min_units/step/max_units 对应 volume_min/step/max。若定义合约数量，需连同 point_value 和 commission 按 contract_size 一起换算。 |

[Signal 和 BarFrame 定义](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/core/types.py#L14-L87>)把 spread 注释为价格单位，但 [frame_from_df](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/data/store.py#L85-L96>)直接复制原 spread，而 [新研究加载](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/validate_strategy.py#L12-L18>)显式乘 point。不能只靠类型注释断言两条已有路径单位相同。共同输入必须从同一原始列一次性正规化，明确 source_spread_unit、point、归一化后的 spread_price。若从 BarFrame 适配，要先确认来源是否已换算，防止漏乘或二次乘。当前未读取原始数据验证其实际单位。

## 费用、风险与 fixed exits 的共同协议

- 两组使用同一 bid OHLC、UTC 索引、bar duration、tick、成本表、区间与 warmup，分别独立运行相同 execute。候选比较不混用旧 M1 执行与新 M15 执行。当前 execute 以同一 f 同时表示信号下标和执行周期，不能仅把 M1 换进去就称 M1 等价回放。
- 一份 config 固定 initial_equity、risk_cash 或 risk_fraction、point_value、unit_step/min/max、daily_loss_fraction、slippage、commission_per_unit、max_holding_bars、fill_risk_policy、min_reward_risk。费用 floor 使用事前声明的假设，不从全样本正点差中位数选择。所有成本均以价格或每单位单边现金明示。
- 首轮建议固定现金风险作候选消融，并将旧 always_in multiplier、floor_risk_mult、重入 risk_mult 留在 ledger 不应用。应用旧风险乘数会成为另一种策略实验。v064 1% 风险、四并发和复杂日风控不能等同于新单仓模型。
- fixed exits 定义为单一事前 stop 与固定 K 倍 target，加共同 max holding 和同一日亏损保护。明确 exit_on_opposite_strong=False、trail_structure=False、management_plan=None，不启用 managed execution。日亏损保护仍可能产生退出，不能宣传为纯 SL/TP。
- 新 execution 使用挂单时风险计算 units，planned_risk_cash=units*planned，并非必等于预算。默认 resting_stop 接受 gap 带来的实际风险增长。research_strict 会事后于 fill 时拒绝风险超额订单。两个模式都要预先选定并对两组一致，不得择优切换。建议首轮遵从现有 resting_stop，另行标注 gap 风险，后续如做 strict 仅列敏感性分析。
- 新执行保留 stop-first、fill bar adverse stop、fill bar 不记有利 target 等政策。[执行细节](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/execution.py#L47-L105>)同样施加到两组。close_at_end 的选择一致，并报告期末 pending/open 状态。

共同执行能消除两组费用/退出实现差异，但不能证明两个策略在生产环境下表现等价。

## target 设置与旧新 bid/ask 的关键差异

旧 [make_signal](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/base.py#L46-L74>)在信号生成时设 tp1 和 tp_remote，DowntrendWide 会在 filters 阶段扩大 stop 并重算两个目标。[SimBroker fill](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/exec/sim_broker.py#L138-L172>)按 sig.entry 及 planned risk 建目标阶梯，实际滑点成交不会平移原阶梯。旧 buy stop 用 ask high 触发，sell stop 用 bid low。旧 short 平仓用 ask。

新 [execute 挂单阶段](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/execution.py#L159-L184>)对 short stop 和 target 加信号时 spread，长单 planned entry 加 spread 与 slip，实盘填充阶段使用当根 spread。因此价差变化也会影响实际风险。共同实验直接采用该新政策，不将旧目标或 old fill 当新 signal entry。新 H2 的原 target 也是 [候选收盘时计算](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/video_entries.py#L175-L198>)，应留底，再在共同 fixed-K 实验中统一重算。

## 确定性过滤器的因果性审查

按 [build_llm 的确定性工厂顺序](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/llm/bundle.py#L38-L95>)并结合 v064 JSON 和模型默认值，核心启用链为 DowntrendWideLongFilter、VarianceRatioFilter、PaRangeTradeGate、AtrFloorGate、RegimeSwitch、H1AlignGate。生产顺序必须在适配器 manifest 输出，不能用 filters=[] 冒充保留确定性过滤。

| 组件 | 静态审查结果 |
| --- | --- |
| [周线与日线 gate](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/htf_filter.py#L34-L54>)、[RegimeSwitch](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/regime_switch.py#L33-L50>) | 虽在全序列上聚合，但映射使用周线 shift(1)、日线 strength.shift(1)。当前信号只读前一完整周期，未发现前视。需验证交易日时区边界与缺周行为。 |
| [DowntrendWide](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/downtrend_wide.py#L37-L81>) | 使用前一完成周 slope 与当前已收盘 ATR，信号收盘时可知。它会修改 stop/target 和 max_stop_atr，不能只记录 pass/fail。 |
| [VR](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/vr_state.py#L26-L46>) | trailing rolling 后整体延后一根，无未来 return。 |
| [PA range gate](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/pa_range_gate.py#L29-L41>)、[ATR floor](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/pa_atr_floor.py#L40-L67>) | 读取 f[i] 的已收盘特征，ATR floor 可能写 floor_risk_mult。收盘决策无前视，不能搬到当前尚未收盘执行 bar 开始。 |
| [H1Align](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/h1_align.py#L63-L92>) | 重建各小时最后 close，searchsorted 映射到 signal bar 开盘小时之前的小时。即使全数组构建，也不读当前小时结果。这个设计在整点收盘信号上偏保守，不应擅自改成最新完成小时。 |
| [SessionActivity](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/session_state.py#L25-L35>) | 分小时与总体 expanding mean 都先 shift(1)，未发现全样本平均泄漏。是否启用由完整参数决定。 |
| [RollingR](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/regime_registry.py#L27-L41>)、[Kelly](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/kelly_gate.py#L22-L39>) | 是已实现成交反馈 gate，v064 对应开关关闭。原 runner 先处理成交，再在收盘扫描，反馈因果但依赖执行。若后续启用，独立扫描无法把空状态过滤器视为忠实重放，必须接共同已平仓反馈。 |
| [BOS](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/bos_state.py#L23-L39>)、[PatternRuleGate](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/setups/pattern_gate.py#L46-L59>) | BOS 只迭代到 i，pattern 明确只传入截至 i 的切片。此处未发现未来输入。pattern 内部细节未逐项验证，首轮不新增启用。 |

旧 [compute_features](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/features/compute.py#L77-L128>)的 centered pivot 窗口通过 conf=idx+swing_n 延迟发布，swing levels 仅消费 conf<=i。[zones](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/zones/build.py#L14-L41>)同样以 conf 筛选，前日高低使用日聚合 shift(1)。其余 ATR、EMA、overlap、vol_rank 为 trailing 或递推。静态查看未发现主候选生成在收盘 i 使用 i 后价格，但这不替代 prefix-invariance 测试。

**已证实的旧执行前视仍成立。** [SimBroker](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/exec/sim_broker.py#L213-L215>)在执行主周期内调用 ratchet_sl_scaled(..., i)，完整 f.atr[i] 尚不可知。该问题属于旧持仓执行，不能据此断言收盘候选过滤前视，也不能因为换成新 fixed exits 就把完整 v064 宣称已修复。先前证据见 [执行审计](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/EXECUTION_AUDIT.md#L11-L21>)。

## 数据与特征生成约束

[历史重建工具](<D:/project/2026/PA_Agent/PA_Agent/tools/eng_rebuild_m15_from_m1.py#L27-L50>)按 UTC M15 bucket 从 M1 汇总 first/max/min/last，spread 用 last，保留 M1 起点以前旧高周期数据。它并不强制每个 bucket 有满 15 个 M1，末尾半根也可能成为已输出 bucket。后续只使用明确已闭合且有覆盖标识的主周期，检测尾根、重复、缺口、OHLC 几何与时间单位，不重新生成历史。

[旧 DataSet](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/backtest/api.py#L27-L39>)只是读现成 parquet 并计算 features，不会自动执行重建。旧特征前日边界使用 ts_server，缺失时默认 UTC+2，[对应实现](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/features/compute.py#L239-L256>)。旧 session 另用参数 offset，新 executor 日锁用 f.index.date()。统一执行采用 UTC 日锁是研究政策，不能称保留旧 broker 日风控。原始 ts_server 留底，不用固定 offset 冒充历史夏令时恢复。

新 [build_features](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/features.py#L6-L39>)检查索引与 OHLC，产生 trailing ATR/EMA 和 ready。旧 candidate features 与新执行特征可分别计算，但必须对齐同一原始 bar 行与共同起始可交易 mask。旧 300-bar warmup 与周线/H1 长期状态有不同记忆长度，不可截一小段再宣称与全历史起算完全等价。

## 建议实施顺序与验收

1. 新研究脚本读取明确路径的版本参数与本地市场数据，构造独立 Params、BarFrame、compute_features、Ctx，禁用 LLM，不实例化应用 settings 或真实缓存。可直接构造确定性工厂链，避免 build_llm 默认 cache 初始化。若复用 build_llm，必须传 NoCache 且三项模式明确 off。
2. 逐根记录 scan 原始主 setup 列表，session/event/dedupe 的取舍单独写入 ledger。用于 filtered 组时遵守旧 Engine 的 session/event gate、dedupe、过滤器顺序和 post-filter stop cap。账户 sizing、持仓 gate、挂单替换与重入留给研究边界说明，不偷渡旧成交状态。
3. 新 H2 从 annotate_attempts 的 prospective candidates 提取，保留 invalid 候选与拒绝原因。固定使用显式 bar_duration，不从未来间距推断当时是否可知。
4. 两组分别转换到 SIGNAL_COLUMNS，使用相同固定 K、成本和风险 config 调用 execute。保留所有 ledger 行，建立 original_id→surrogate→最终 status 的一对一关联，输出每类计数与原因。
5. 先用合成少量 bar 验证时钟、buy/sell bid/ask、expiry、spread 单位、gap、fill-bar stop、short spread 只加一次、同根排序。再做固定短窗口 prefix 对照，比较每个候选 id/几何值/filter 决策，验证完整输入和截至当根前缀一致。无须普通 pytest，无须全历史回测。
6. 计数守恒必须覆盖 filled、rejected、ignored、cancelled、expired、期末 pending 等互斥终态。filled 指订单曾成交，即使尚有 open position 也不应改成 nonfilled。nonfilled 作为未成交汇总集合使用，不与 expired/rejected 重复相加。独立保留 setup-veto 和 unsupported 类型，禁止仅交付 trades。
7. 第一轮只能回答主 setup 在共同执行政策下与新 H2 的差异。若主代理确实需要完整生产策略比较，再另行设计支持 limit、多仓、账户状态、同区抑制、挂单替换、退出事件回调及反馈 gate 的研究执行器，并重新定义 fixed exits 下重入触发规则。那是新的策略变体，仍不能不加限定地称 v064 replica。

## 最重要的风险

- 幸存偏差来自以 trades 或旧 admitted orders 作为候选源，已明确禁止。
- 主 setup 研究集合不包含 limit 重入，也不保留旧 money sizing 与多仓状态。与生产 v064 的绩效不可互换。
- 新旧 buy-stop 触发报价不同。统一使用新 bid-trigger 政策会改变成交集合，需在结论首页说明。
- spread 数据单位有跨路径不一致风险，历史缺失与零 spread 不等于免费成交。本文未验证 parquet 的实际单位或覆盖。
- 旧参数包含同样本反复筛选的明示警告，主 setup 消融仍是 retrospective research。共同执行不能创造独立 holdout。
- 静态因果性审查未运行 prefix 测试，不给出“全部确定性链已证明无前视”的认证。
- 本轮不实施适配器、不产生回测、不扩大研究范围。是否进入短窗口验证及后续实验由主代理结合整体审计决定。
