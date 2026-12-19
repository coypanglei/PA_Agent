# 独立核心审查

## 范围与结论边界

审查者 core-review。初轮新增本报告与 [test_price_action.py](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/test_price_action.py>)，后续按主 agent 扩展授权新增 [test_source_extensions.py](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/test_source_extensions.py>)。未修改核心源码或其他 agent 文件，未读取 settings、凭据或秘密，未运行 live，未访问外网。先通读新包七个 Python 文件，再编写独立 unittest。包用 importlib 从目录加载，绕开应用父包初始化与 pytest/conftest。使用 -B 并设置 dont_write_bytecode，避免写入缓存。

本审查验证确定性人工样本中的实现行为。它不能证明全部分支、全部市场路径、实盘可执行性或视频原意完整还原。状态机测试有意直接构造 closed-bar features，以隔离状态转换逻辑。执行测试直接构造 signals，保证触发成交、撤单、日损和退出分支。另有从人工原始 OHLC 运行完整流水线的非空信号测试。

## 复跑

从工作区根目录使用以下命令。该命令不会读取项目运行设置。


```bash
"C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe" -B PA_Agent/research/pa_rebuild_v2/test_price_action.py
```

## 已发现并上报的缺陷

### 高优先级，挂单结构失效后仍可成交

初始信号为 long entry101、stop99、target105、expiry4。bar0 OHLC 为100/100.5/99.5/100，bar1 为100/100.5/98/99，bar2 为100/101.5/99.5/101。

旧执行器在 bar1 未到入场价时完全忽略 low98 已破 stop99。bar2 恢复后按101成交，形成已经失效的旧 setup 交易。反例测试断言应取消挂单并且无仓位，未断言旧错误行为。问题通过 send_message 同时发给 strategy-core 与 lead。主 agent 已授权源码作者修复，且回归测试通过。现规则为未触发挂单的 bar 在收盘确认结构失效后取消，避免借用当根后续 low/high 阻止同根已发生的成交。long 与 short 的原始 bid stop 比较均已测试。

更广泛的背景失效尚需策略定义。execute 只接收 features 和 signals，不接收 states/journal，没有一般性的背景改变撤单机制。修复结构 stop breach 不能等同于所有 setup 前提失效均已处理。比如背景从顺势切换为区间后，是否仍应保留原顺势挂单，需要显式政策与独立测试。

### 中优先级，StrategyConfig 字符串类型校验

旧版 StrategyConfig(breakout_atr='0.1') 可构造成功，之后在算术运算中失败。StrategyConfig(strong_body='0.6') 在配置阶段产生 TypeError。测试要求非法数字类型在配置边界统一 ValueError。两个反例均已抄送源码作者与主 agent。作者已修复，严格 ValueError 回归测试通过。

### 中优先级，时间标签容易被当成信号可用时间

输入索引若为 bar OPEN，generate 输出的 signal.time、states.time、journal.time 仍是同一个 OPEN 标签。决策实际使用整根 OHLC，只能在该 bar CLOSE 后取得，订单最早下一根执行。当前按序号执行的测试通过，不能由此把日志 time 当作可交易时刻。建议文档明确 bar label 与 decision availability 的差别，调用方持有周期/交易日历时再显式计算 close time。此次只要求披露，不猜测不规则 bar 的 close 时间。

## 执行模型的重大研究限制

1. 初版在跳空入场风险超预算时事后拒绝模拟成交，会过滤跳空交易与尾部亏损。审查上报后，主 agent 要求源码作者将默认政策改为 resting_stop。现默认保留原计划 size 与 R 分母，在不利 OPEN 加滑点成交，实亏可超过1R。旧过滤政策仅允许显式 research_strict，不能用于声称真实执行风险控制。测试分别覆盖两种政策。
2. 默认 trigger bar spread 从0.1增至0.3仍保留 resting stop 成交。research_strict 仍可事后拒绝，该模式必须独立标注研究偏差。入场 gap 已越 target 时默认仍成交并立即按原 target 给出保守亏损，此假设并非真实撮合的完整描述，需要 tick 或 broker 契约进一步校验。
3. OHLC 内路径不可知。成交根计不利 stop、延后有利 target，既有仓位同根同时触 stop/target 按 stop。它是明确的保守模拟约定，不能还原实际先后。既有止损 gap 按不利 OPEN，目标 gap 最多给既有 target。极端路径仍需更细粒度数据校验。
4. bid OHLC 与人工 spread 是报价近似。short stop/target 转为 ask 域，固定 spread 下多空 stop 成本对称测试通过。输入若非真实 bid 报价，结果会改变。未覆盖真实 tick 流、动态佣金、交易所撮合、流动性、融资/隔夜费或服务器拒单。
5. 日损按输入索引 date 分日，收盘 mark-to-market 触发的日损动作在下一根 OPEN。它不是逐 tick 风险硬上限，gap 可以突破预算。跨日持仓的浮动权益日初基准、经纪商日界线和时区仍应明确定义。
6. 默认保留未平仓位与挂单。final_equity 是已实现资金，不能直接解读为期末含浮盈亏净值。close_at_end=True 的强平会改变截止点结果，因果 prefix 测试使用默认 False。

## 测试覆盖的可核查行为

- 人工原始 OHLC 的 prefix 一致性与未来 suffix 三倍扰动，比较 features、states、不可变 signals、journal 与截至截断点已平仓 trades。
- 非空 second-entry signals 的 feature 层 prefix/suffix 测试，独立直接 signals 成交后的 execution prefix/suffix 测试。未来执行 lifecycle status 会改变，故不将 full-run 最终 filled/expired 注解当作过去决策。
- 当前信号 bar 不成交，次根触发，成交根不利 stop，同根 target 延后，long/short 同根 stop优先，既有 stop gap 亏损可超1R，target gap 无额外收益，默认入场 gap 与 spread 扩大继续成交，research_strict 风险拒绝。
- 点值10、spread0.2、slippage0.1、双边 commission 合成账单，净损益、final_equity、planned_risk_cash 与 R 分母一致。最小仓位与成本后 reward/risk 拒绝。
- 单挂单/单仓位约束、同根重复 signals 忽略、到期 bar 盘中仍可成交，未成交则当根收盘过期且允许接续新候选、已实现日损锁定、翌日重置、浮亏日损次根退出、最大持仓、截止强平 opt-in、反向强 bar 次根退出、移动 stop 仅次根生效。
- 背景确认根数、方向反转确认、range 转换、breakout 即时背景，以及 breakout→follow→test 严格先后。
- second-entry 的 pullback→first→opposite→second 严格有序，缺少 opposite leg 不触发、expiry 与 invalidation。
- 同 bar 实际同时产生 BP 与 SE 的人工样本，确认固定 BP→RR→SE 优先。enabled_setups 只是成员筛选，反转 tuple 不改变优先级。同根较后信号被执行器忽略。
- 原始 OHLC 几何、逆序/重复索引、NaN、负 spread 拒绝，输入 frame 保持不变，AST 检查核心仅导入 math/dataclasses/numpy/pandas 与本包相对模块。

完整分支覆盖百分比未测量，不声称达到100%。首次比较暴露的 None/NaN 与 pandas dtype 推断差异已在测试中仅对空值表示归一化，实际信号与交易字段继续逐项比较。

## PA 语义与视频缺口

源码作者已确认以下为研究代理规则。

- 冻结主策略 second-entry attempt 使用方向蜡烛加突破上一根 high/low，不要求收盘越过上一根极值。它未等同完整视频 H1/H2、L1/L2 计数。后续独立 video_entries 实验改为颜色无关的严格相邻 high/low 计数，见扩展审查。
- breakout follow 是 memory 窗口内后续方向推进，默认最多12根，并不保证紧邻 breakout。retest 必须更晚。
- 市场背景基于 EMA slope、效率、重叠率及确认根数。阈值属于量化假设，无法仅因变量名称为 narrow_channel/broad_channel 就声称识别了讲师的所有背景语义。
- 冻结主交易入口仍只有 breakout_pullback、second_entry、range_rejection 三类 setup。后续独立观察层 structural 和 video_entries 实验另行审查，未把复杂观察事件接入主交易入口。三角形、铁丝网、楔形、最终旗形、主要趋势反转、双顶双底等没有独立完整实现。结构支撑阻力、趋势线破坏与极点测试也没有完整多层级模型。
- 固定优先级、固定窗口、结构 stop buffer、RR目标、measured move 替代规则及可选管理开关都需参数敏感度、案例复核与消融，不能当成视频唯一可行解释。

现有 [source_audit.md](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/source_audit.md>) 明确33集全片语义审阅与完整规则时间戳映射未完成。本审查没有完整观看/收听视频，不能声称视频已完全理解。应将可验证视频原话、规则解释和代码近似分别维护，建立正反人工案例后再讨论策略覆盖率。

## 最终复核记录

首次31项运行得到28通过和3个明确 expectedFailure，分别跟踪结构撤单与两个配置类型反例。源码作者完成已授权修复后已移除所有 expectedFailure。随后默认gap执行政策纠正为 resting_stop，并增加默认成交、原始size/R、点差扩大与跨越target案例，33项严格测试全部通过。最终扩展到35项，bundled Python -B 实测 Ran 35 tests in 1.617s，OK，exitCode=0，无 expectedFailure 或 skip。主 agent 仍应复核 diff 并独立复跑。无源码修改由本审查者完成。

## Structural 与 E19 source-entry 扩展审查

主 agent 后续授权本审查者新增 [test_source_extensions.py](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/test_source_extensions.py>)，并继续更新本报告。已通读 [structural.py](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/structural.py>) 全158行与冻结 [video_entries.py](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/video_entries.py>) 全261行，以及两份规则说明。源码仍由各自作者维护。

### 结构定义与验证

Structural 的 pivot 是单尺度 ATR 方向变化极点，候选更新时冻结该根 ATR，满足反向收盘位移与最小间隔后才确认。它没有固定左右窗口的未来pivot回填。测试验证所有33个前缀和各截断点未来suffix四倍扰动，已确认事件、嵌套protected/gap快照均保持过去不变。pivot高低交替、pivot_bar严格早于confirmed_bar，事件available_bar等于确认根，保护引用的两个pivot必须提前确认。

保护必须由更晚收盘突破前一个已确认同向极点后才成立。MTR 起点使用破坏既有保护结构，固定最后已确认原趋势极点。break之后形成的reaction pivot必须先确认，之后更晚根测试原极点、更晚根反向强突破reaction水平、更晚根强推进才确认候选。确定性样本break22、test26、opposite31、confirmed32，短期过期和接受原趋势更高极点的失效案例也覆盖。镜像样本确认相反方向MTR，平盘和单边样本不凭空产生pivot。

同bar可以破原保护并获得反向旧结构的保护，不代表同bar已经确认MTR。该约定与作者确认一致。三棒wick microgap与隔夜gap不同，测试创建区间、部分填补、完整填补、到期及嵌套快照不被未来修改。复杂结构事件全部为观察输出，未接入主run或订单生成。

局限仍包括单尺度pivot、未确认新极点不作为MTR目标、没有trendline break入口、多尺度结构树或完整wedge/triangle/final-flag识别。详见 [STRUCTURAL_RULES.md](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/STRUCTURAL_RULES.md>)。测试通过证明此研究定义的因果实现，不证明它完整复现视频。

### E19 候选与实际尝试

独立实验 e19_attempts_v1 与原主策略分开。人工样本明确使用阴线越前高作为多头尝试，镜像用阳线破前低。连续严格越高/低只算同一次尝试，不越或相等作为pause。每个pause收盘都预先生成下一尝试候选，包括不会触发的候选和数据最后一根候选。候选编号是条件编号，不能称该尝试已发生。

测试遍历每个prefix并修改后续bar验证已存在候选不依赖未来是否触发，不删除末根候选、不回填过去候选。严格跨上一根极值但不足一tick的离网样本只产生attempt事件，候选到期，不假称订单成交。一tick来自显式instrument metadata，缺失tick拒绝，不根据ATR推导。这里人工0.1只是fixture，非真实品种规格。known duration输出close时间，未知duration不猜时间，context错位拒绝。

实际runner只提交第二次候选。人工样本bar4候选在bar5未到价格后当根收盘expired，bar5新候选进入pending，bar6实际成交。测试断言signal生成根和fill根不同，截止bar5时仍有真实pending。直接execution三根连续one-bar候选的状态依次expired、expired、filled，验证到期收盘清理不会丢失隔根候选，且最后eligible bar仍可成交。执行journal与不可变decision也逐prefix比较。

同根先按旧direction解析已存在候选的盘中触发，再处理当根close的context reset。已到价的观察不因稍后收盘换向而消失，reset根不重复用作新候选。OHLC无法判定outside bar内先后，candidate_trigger事件不等于真实filled。所有候选与attempt计数独立于执行是否因成本、仓位等被拒绝。

默认sticky EMA背景、滚动极值anchor、ATR止损buffer、timeout与退出目标仍是研究近似。外部context需调用者保证历史可用，索引对齐不能证明因果性。未用主策略初版正负收益判定这些语义。详见 [VIDEO_ENTRY_RULES.md](<D:/project/2026/PA_Agent/PA_Agent/research/pa_rebuild_v2/VIDEO_ENTRY_RULES.md>)。

扩展审查发现 NaT duration会错误标为已知close、bool direction被当作1接受，两项低优先级验证问题已报source-entry并抄主agent。作者已修复，新增严格ValueError回归均通过，没有固化旧行为。原import allowlist仅排除selftest前缀脚本，生产模块仍严格禁止importlib等非允许依赖。

### 扩展复跑与版本

扩展15项 unittest 实测1.054秒全部通过，无expectedFailure/skip。原35项复跑0.741秒全部通过。核心selftest、structural selftest、迁入包内的video-entry selftest均用bundled Python加-I -B运行通过。命令从工作区根目录执行。

```bash
"C:/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe" -B PA_Agent/research/pa_rebuild_v2/test_source_extensions.py
```

审查时源码SHA-256如下，后续改动需重新运行测试并刷新证据。

| 源码 | SHA-256 |
|---|---|
| [structural.py](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/structural.py>) | 1f0fec6fadc1b1cecee594b7f0d716b90ce93bcc550e97cdb42594418d0a283f |
| [video_entries.py](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/video_entries.py>) | 9ab75d468d8db89906f7fd41c064d4c8cd6a92082eee1ee423c4bbd813d8e0d7 |
| [execution.py](<D:/project/2026/PA_Agent/PA_Agent/pa_engine/price_action/execution.py>) | 5264353f3729ca598be2c811620ec2d0fa4f5df8a3f1c1adbbc5b32b718f3aad |

