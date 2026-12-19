# E19 候选挂单与实际尝试计数规则

独立实验版本为 `e19_attempts_v1`。本实现先验证原片语义及因果时序，背景、结构锚点和退出使用明确披露的研究近似，不承诺收益或胜率，不根据测试结果调整参数。

## 原始资料与审阅范围

已全文读取[原片逐秒 OCR](<video_transcripts/E19.jsonl>)全部1041行，包含空字幕及片尾。只在理解时删除空格并合并相邻重复内容，未修改原文。OCR 未核验音频，sample_time 是滤镜名义时间，不能宣称已完成音画逐帧核验。也已读取就绪的[E19 完整审阅](<episode_reviews/E19.md>)。

- [147–181秒](<video_transcripts/E19.jsonl#L148-L182>)明确数的是趋势尝试恢复的次数。多头回调中首次 high 严格超过前根 high 为 H1。连续越高仍属于同一次，暂停后再次越前根才算下一次。空头按 low 对称计数。棒色不参与这一定义。
- [196–218秒](<video_transcripts/E19.jsonl#L197-L219>)在34号阴线收盘时即可挂其 high 上方一 tick 的突破买单，下一根越过后才成为 H2 入场棒。实现不会等强阳入场棒收盘后再挂其更高位置。
- [303–328秒](<video_transcripts/E19.jsonl#L304-L329>)使用此前上涨起点之外的宽止损。如何自动找出上涨起点仍是研究问题。
- [562–623秒](<video_transcripts/E19.jsonl#L563-L624>)说明突破原趋势极值后重新计数，并讨论强破坏后的不同计数方式。本实现选择明确的结构失效复位，没有实现人工嵌套尺度 H3/H4 解释。

## API 与返回值

[新模块](<../../pa_engine/price_action/video_entries.py>)提供以下接口。


```python
a = annotate_attempts(frame, context=None, config=None)
events, candidates = a
states = a.states
result = run_video_entries(frame, config=None, context=None,
                           video_config=None, close_at_end=False)
```

上述是 Python 调用示意，runner 的 context、video_config、close_at_end 为仅限关键字参数。

- `VideoEntryConfig`保存 tick、棒时长、研究参数及冻结的 `pa_config`。
- `annotate_attempts`返回 `AttemptAnnotations`，可解包为 events 和 signals，另有 states 属性。signals 包含所有 H1、H2 及之后的待触发候选。候选的 attempt_number 只表示“若下一棒触发将是第几次”，没有宣称实际尝试已经发生。
- `run_video_entries`接受冻结 `PAConfig`或本模块配置，返回冻结 `PAResult`。传 PAConfig 时可从 frame.attrs 取元数据，也可另传 video_config。显式 PAConfig 覆盖 video_config.pa_config。
- runner 只提交 attempt_number 等于2的候选。结果 signals 保留全部 H2 候选决策及执行状态，包括结构或 ATR 不可用时明确拒绝的记录。journal 保留全部候选、实际尝试、越价、到期及复位事件。
- 复用冻结 build_features 和 execute，不调用旧 generate。execute 对 strong 的导入只用于原有可选退出机制。

## 时间与无未来信息约束

输入 DatetimeIndex 标记棒 OPEN。每行完整 OHLC 是到该棒收盘才可观察的数据。显式配置 bar_duration，或设置 frame.attrs['bar_duration']，即可记录 available_close = index + duration。缺少时长时记录收盘阶段，available_close 为未知，不利用未来索引间距猜测时长。NaT 和非正时长会被拒绝。

逐棒顺序为先按上一收盘已存在的方向和状态解析实际价格越过与候选到期，再评估本收盘背景及复位条件，最后决定是否发新的下一棒候选。既有挂单可在盘中触发后，于本棒收盘才观察到背景失效。outside bar 同时越高并破结构时，OHLC 无法确定盘中先后，因此事件只记可观察事实，不能推断成交路径或有利收益。

等高和等低被明确视为暂停。这是本任务采用的非严格越价边界。暂停当棒收盘即可发下一次候选，之后每个暂停棒收盘都可重挂，未触发者也完整保留。连续越价过程不重复计数，也不另发下一次候选。真实 high/low 严格越前根就计数，不依赖棒色、订单是否被拒绝或是否已有持仓。

若输入价格不在 tick 网格，严格越前高可能不足一 tick，此时实际尝试成立但订单阈值尚未达到，两者分开记录。本模块不静默把行情吸附到网格。实验者应提供与合约最小变动一致的行情。

订单只在下一棒有效，expiry_bar = signal_bar + 1。最后一棒产生的候选仍保留，不能因没有未来数据而删除。只有真正到下一棒观察越价后才新增 trigger 事件，不回填历史候选。执行状态和执行初始风险允许随生命周期变化，原始候选证据、状态和事件保持前缀一致。

## 背景与复位研究假设

默认背景采用明确的 sticky_EMA_research。闭棒 EMA 斜率除以 ATR 超过正负阈值时改变方向，中性带内保留原方向。本模块没有复用旧分类器，没有声称 EMA 能完整表达原片牛旗背景。

人工 context 必须是与输入索引完全一致的 DataFrame，direction 只接受 -1、0、1，不接受布尔值。可提供 background 标签及当时已知的 structure_anchor 趋势起点。外部标签是否具有未来信息由调用者负责，索引校验不能证明标签本身因果。区间研究可显式提供计数方向和背景，同时自行验证交易资格。

首次不继续严格越价的棒启动回调。方向改变、超时、close 严格越过结构锚点反侧，或 high/low 严格突破此前有利趋势极值，会在该收盘复位。新趋势极值使用 high/low，未要求 close 突破，这是明确研究选择。等极值不复位。复位棒本身不会立即再作为新回调候选。

在方向启用和每次复位时，默认锚点取截至本棒的 trailing lookback 最低 low 或最高 high，并在回调期间保留。这只是趋势起点代理，不能保证等于原片图中的上涨起点。人工 structure_anchor 在每次收盘覆盖后供后续棒使用。

## 参数来源

| 规则或参数 | 默认及来源 |
|---|---|
| 严格越前根 high/low，连续过程只计一次 | E19 147–181秒定义 |
| 入场缓冲一 tick | E19 196–218秒例子 |
| tick_size | 必须显式来自配置或 frame.attrs 的真实品种规格，无默认值，不从 ATR 或小数位猜测 |
| order_lifetime_bars | 1棒，按片段 next bar 及任务要求实现，其他值拒绝 |
| setup_expiry_bars | 12棒，研究生命周期选择 |
| structure_lookback | 20棒，研究结构起点代理 |
| stop_buffer_atr | 0.10，研究结构止损缓冲 |
| ema_slope_atr | 0.05，研究 EMA 背景阈值 |
| 特征窗口 | 冻结 PAConfig.features 的研究默认 |
| 止盈 | 冻结 trend_target_r，默认2R。人工 broad_channel 背景采用 channel_target_r，默认1.5R。均为研究退出 |
| 成本、仓位、RR、可选结构跟踪及强反向退出 | 冻结 execute 与 PAConfig 的研究执行模型 |
| 旧 generate 的最小/最大 ATR 风险门槛 | 未导入，执行器保留风险有效性、成本RR与仓位检查 |

自测使用0.25作为合成价格 tick，仅为测试夹具。黄金、EURUSD 等实验必须分别提供实际规格及对应报价成本，不能统一猜一个0.01。

## 冻结执行依赖

runner 使用 lead 协调、strategy-core 完成的 execute 到期修复。订单在 expiry_bar 盘中仍可触发，至该棒收盘先清理到期订单，再处理本收盘发出的替换候选，从而保留逐棒重挂能力。本 agent 没有修改 core。执行器继续采用一个挂单、一个持仓、bid 报价、成本及风险检查、入场棒保守止损、可选数据末平仓。

## 测试及源哈希边界

从真实 git 根以隔离 Python 模式运行[独立自测](<../../pa_engine/price_action/selftest_video_entries.py>)，例如 python -I pa_engine/price_action/selftest_video_entries.py。隔离模式避免包内 types 文件遮蔽标准库。合成多空测试覆盖阴线 signal 和 trigger、连续越价计一次、等高暂停、所有触发前候选、未触发不计数、逐棒到期重挂、next-bar 成交、新极值、超时及结构背景复位、全部 annotation 前缀、修改后缀和执行前缀一致。测试不涉及参数优化或收益承诺。

独立验证框架应将 e19_attempts_v1 单列为策略版本。逐相对路径计算 SHA-256 并确定性聚合时，策略源只包含实际使用的新模块和冻结依赖，禁止把其他 agent 的兄弟文件一起纳入。

- [video_entries.py](<../../pa_engine/price_action/video_entries.py>)
- [__init__.py](<../../pa_engine/price_action/__init__.py>)，包加载边界
- [config.py](<../../pa_engine/price_action/config.py>)
- [features.py](<../../pa_engine/price_action/features.py>)
- [types.py](<../../pa_engine/price_action/types.py>)
- [execution.py](<../../pa_engine/price_action/execution.py>)
- [strategy.py](<../../pa_engine/price_action/strategy.py>)，仅作为 execute 的 strong 辅助函数依赖

自测及本文档可单独计算证据哈希。依赖中存在旧策略文件不代表调用了旧 generate。
