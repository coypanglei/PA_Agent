# 多尺度 PA 背景观察器

## 集成 API

新增 [context.py](<../../pa_engine/price_action/context.py>)，只依赖 stdlib、pandas 与包内结构层。没有读取 settings、live、网络，没有安装依赖或执行交易实验。已有文件保持不动。

```python
from pa_engine.price_action.context import ContextConfig, build_context
context = build_context(frame, ContextConfig())
# 主代理集成时可将 context 传给 run_video_entries 的 context 参数。
```

接口为 build_context(frame, config=None) -> pandas.DataFrame。输入是已闭合 OHLC，唯一、递增、无空的 DatetimeIndex。时间标签原样保留，输出观察值在对应棒收盘才可用。若标签表示开盘时间，调度方须加实际 bar_duration 才得到可用时刻。模块不推断周期、tick 或时区。输出与 frame.index 完全一致，包括空输入。

| 字段 | 契约 |
|---|---|
| direction | int64，-1/0/1。趋势阶段只允许慢保护方向，range 与 transition 为0。它是下游顺势权限，并非完整多空压力信息。 |
| background | breakout、narrow_channel、broad_channel、range、transition，带前态记忆。 |
| structure_anchor | float64 有限价格。优先当前慢保护pivot，失效后保留已知趋势起点。尚无慢趋势时回退首根close，evidence明确标记 research_first_close_fallback。 |
| evidence | 独立行字典，保存慢保护、快慢事件、边界、原方向倾向、回调、缺口与状态变化。不得由调用者原地修改。 |

入口兼容 [video_entries.py](<../../pa_engine/price_action/video_entries.py#L80-L99>) 已有 context 校验。[run_video_entries](<../../pa_engine/price_action/video_entries.py#L218-L261>) 可直接接收本输出。本次未运行该交易接口，未改默认策略或替换 runner。后续集成应显式传参，保留原有对照组。

## 时序与多尺度

完整输入只调用两次 annotate_structure，分别使用 fast 和 slow，随后一次向前状态机。没有逐棒重算全prefix，模块也不缓存调用者的可变DataFrame。调用者可按不可变输入与配置缓存完整结果。结构层自身维护pivot/gap/event列表，因此整体复杂度仍受既有结构层实现影响，不宣称整个依赖严格 O(n)。每行完整事件与活跃缺口快照也有内存成本。

快慢两层都处理同一已闭棒序列，尺度来自不同反转幅度与确认时间。这是双结构尺度，并非重采样高周期。默认 fast reversal_atr=0.8/min_pivot_bars=1，slow=2.5/3，均为研究假设。

- 慢pivot只在结构层确认当根可知。慢保护需pivot后继续越过前极点才生效。趋势授权还要通过接受计数。
- 慢保护突破先中性化，快层反向腿或局部保护突破不授权翻转大背景。
- 两个已确认慢pivot在中性阶段建立固定大区间。新pivot、rolling高低、局部破位和时间流逝都不会使这对边界悄悄缩小。已有区间中保护失败也保留原边界。
- 慢保护存在，且收盘连续越过该方向原区间边界，才释放区间并进入突破。边界突破的可用时间严格在当下，不回填到早先pivot。
- 突破后首个停顿转通道。回调较深或较久转宽通道。多次反向快腿并伴深回撤可中性化为区间。新高本身不会把所有通道棒重新命名为尖峰，后续新慢保护可重启突破。
- range/transition direction=0，但 evidence.slow_direction 保留上次明确慢方向。这不是经校准的51:49概率。

## 证据与研究参数

所有下述阈值都是可检验研究假设，不能称课程数值规则。Config同时验证 fast/slow 类型、尺度次序、整数确认根数和有限阈值。

| 配置或证据 | 定义与限制 |
|---|---|
| acceptance_bars=2 | 慢保护出现后，连续收在同一固定大边界外才接受，不要求未来跟随已知。 |
| boundary_buffer_atr=0.1 | 当下slow ATR边界容差，非课程给出的通用值。 |
| broad_depth=0.33、broad_bars=4 | 当前回吐相对已知趋势起点到运行极值的幅度，或距最近极值时间，用于宽化。 |
| neutral_depth=0.70、neutral_opposite_legs=2 | 深回吐与两次反向已确认快腿联合中性化，不是固定20根开关。 |
| pullback_depth_fraction | 当前棒最不利极值相对趋势已运行幅度，可超过1。不是每个局部摆动的独立回吐比例。 |
| pullback_bars、trend_age | 分别记录距趋势极值时间与已知趋势起点年龄，两个时钟独立。 |
| opposite_fast_legs | 自新趋势极值以来确认的反向快腿个数，只是压力代理，不声称已模拟逆势交易获利。 |
| breakout_gap_retained | 价格是否持续留在已接受突破点一侧，填过即不自动恢复。明确几何，不称测量/衰竭已确认。 |
| retained_microgaps | 复用结构层已有严格三棒影线缺口及其剩余空间，保存方向、创建棒与remaining。 |
| slow_events、fast_events | 原结构层带 available_bar/confirmed_bar 的事件，保留原始层级，无未来回填。 |
| last_slow_high、last_slow_low | 最近各侧已确认慢pivot的完整事件字典，尚无则None。供管理适配层选择已知障碍，需自行检查价位是否仍位于当前价格对侧。 |

固定区间取当时最近高/低慢pivot价格的排序包络，确保low≤high。不同时间点的高低标签可能在单向移动后价格交叉，排序是几何研究选择，不表示这些pivot本来就是人工认可的大区间。

## 课程依据与原文行来源

先完整读取 [PA_SYSTEM](<PA_SYSTEM.md>) 与以下8份审阅。原文行号来自这些审阅的引用，未在本任务重新逐行读取全部原始OCR或核验原片音画。审阅说明的OCR、名义秒与概率限制继续适用。

| 语义 | 已读审阅及引用原文 |
|---|---|
| 回调到区间渐变，20根不是硬开关，多尺度可并存 | [E07审阅](<episode_reviews/E07.md#L23-L50>)，引用 [161–252行](<video_transcripts/E07.jsonl#L161-L252>) 与 [602–645行](<video_transcripts/E07.jsonl#L602-L645>) |
| 局部20根突破不能替代大区间边界 | [E08审阅](<episode_reviews/E08.md#L38-L46>)，引用 [422–662行](<video_transcripts/E08.jsonl#L422-L662>) |
| 三棒缺口第三棒才确认，保留与填补 | [E15审阅](<episode_reviews/E15.md#L16-L24>)，引用 [397–508行](<video_transcripts/E15.jsonl#L397-L508>) 与 [719–834行](<video_transcripts/E15.jsonl#L719-L834>) |
| 四阶段、多尺度、首停顿、逆势可获利弱化 | [E18审阅](<episode_reviews/E18.md#L11-L24>)，引用 [294–455行](<video_transcripts/E18.jsonl#L294-L455>)、[640–862行](<video_transcripts/E18.jsonl#L640-L862>)、[997–1063行](<video_transcripts/E18.jsonl#L997-L1063>) |
| 回调深度时间、反向微通道仍可能牛旗 | [E22审阅](<episode_reviews/E22.md#L11-L20>)，引用 [47–104行](<video_transcripts/E22.jsonl#L47-L104>) 与 [517–621行](<video_transcripts/E22.jsonl#L517-L621>) |
| 保缺口、首次次级反转、宽化不能立即翻空 | [E23审阅](<episode_reviews/E23.md#L11-L22>)，引用 [5–125行](<video_transcripts/E23.jsonl#L5-L125>)、[251–337行](<video_transcripts/E23.jsonl#L251-L337>)、[612–709行](<video_transcripts/E23.jsonl#L612-L709>) |
| 重要低点后续强突破才确立、反向连续获利 | [E24审阅](<episode_reviews/E24.md#L19-L21>)，引用 [600–733行](<video_transcripts/E24.jsonl#L600-L733>) |
| 慢背景、段级保护与整趋势起点分层 | [E26审阅](<episode_reviews/E26.md#L12-L20>)，引用 [64–152行](<video_transcripts/E26.jsonl#L64-L152>)、[154–213行](<video_transcripts/E26.jsonl#L154-L213>)、[502–573行](<video_transcripts/E26.jsonl#L502-L573>) |

## 验证与未覆盖

独立执行 [test_multiscale_context.py](<test_multiscale_context.py>)。

```bash
python -m unittest research.pa_rebuild_v2.test_multiscale_context -v
```

最终独立unittest共7项通过，耗时6.565秒。171根真实合成样本产生340个slow事件，五阶段分别为breakout 50、narrow_channel 15、broad_channel 64、range 6、transition 36。逐个比较172个前缀（含空）。另一次5000根合成闭棒全流程耗时0.779秒，仅作本机短性能检查，不外推421k性能。

测试不调用pytest，不加载conftest。真实合成OHLC产生非空慢保护、慢结构破坏、双向趋势、所有五阶段、保留缺口和回调。另有受控结构快照隔离大区间局部突破、保护迟确认和快反向腿的背景权限。对全部合成前缀（含空）比较完整输出，改变后缀检查前缀，镜像检查方向、阶段、anchor和深度，并断言annotate只对完整frame调用两次。

尚未覆盖课程全部背景理解。未做真实行情或收益调参。没有真实高周期重采样、日盘边界、线性通道轨道、已获利逆势limit/stop模拟、MTR完整交易许可、真空磁吸、高潮/最终旗、楔形/三推、三角、区间边缘订单和测量目标。

微gap依赖既有structural定义，它要求严格正空间及gap_min_atr，不覆盖课程可等值相接的三棒gap、实体gap、负gap和开盘gap，且gap_lifetime_bars会使旧gap按研究寿命过期。保留gap当前为证据，未单独改变方向权限或保证窄通道。主代理新增的专用gap观察器可后续显式接入，本模块此版未依赖该并行新增文件。

保守授权有意等待慢保护，纯单向尖峰在首次慢回调与突破确认前可能一直transition，因此会漏早段趋势入场。固定大边界在本版只于接受突破后释放，没有因时间自动作废或动态扩大。这些都是研究选择，需要真实逐棒人工标注检验。
