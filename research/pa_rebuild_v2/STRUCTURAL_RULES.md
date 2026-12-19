# 因果结构观察层的研究定义

## 状态与范围

新增 [structural.py](<../../pa_engine/price_action/structural.py>) 与 [selftest_structural.py](<../../pa_engine/price_action/selftest_structural.py>) 只提供观察事件，没有接入冻结交易版run，也不产生订单。以下是当前实际实现契约，不是已完成视频复现的声明。重要结构使用单一尺度的方向变化pivot，尚未实现多尺度重要性合成。

接口为 annotate_structure(frame, StructuralConfig())，每根已收盘bar输出trend、last_pivot、protected、mtr_phase、active_gaps和events。时间字段沿用输入bar标签，事件只在确认当根输出。pivot_bar表示极点位置，confirmed_bar和available_bar表示事件开始可用的收盘bar，禁止回填历史事件。

## Pivot与保护结构

ATR使用标准Wilder alpha的EWMA初始化，参数及反转阈值属于研究选择。先从首个ATR可用收盘累计位移确定初始方向，再跟踪候选高低点。更高高点或更低低点更新候选并冻结当时ATR，同侧等高不更新候选时间。满足最少bar与收盘反转幅度后确认，且更新候选与确认不会在同bar完成。随后仅寻找相反方向pivot，腿由连续两个已确认pivot构成。

保护地位要求一个已确认高点、后续已确认低点，之后另一个bar收盘突破前高，才将低点标为多头protected pivot，空头对称。保护事件发生在突破bar，不能回填到低点出现bar。程序只有一个当前保护结构，未建完整上下级结构树。

## MTR候选比视频线索更保守

当前起点必须是已有protected pivot的收盘破坏。它没有实现趋势线构建或仅破趋势线的入口。E31的视频线索允许先讨论trendline break，本模块更严格的protected structure break属于研究代理，不能宣称等价。EMA不是本模块或视频MTR的硬性前提，本模块根本不使用EMA。

测试目标使用结构破坏时最后一个已确认的原趋势极点。若刚创新高尚未确认，那个未确认高点不会成为目标，因此该定义可能落后于实际最新极值。候选保存固定目标，不随未来极点重绘。这里有意选择可审计性，但遗漏与延迟必须通过真实逐根标注测量。

结构break之后，要求形成并确认反向reaction pivot，再在更晚bar测试原确认极点。随后另一个bar反向强收盘突破reaction pivot水平，再在更晚bar产生同向强推进，才输出mtr_candidate_confirmed。阶段严格递增，不允许一根bar跨阶段。超过期限或原趋势收盘显著接受到极点外侧会失效。极点接近容差、强棒和失效幅度均是参数化研究选择。

确定性测试中protected_structure_break位于22，测试位于26，反向突破31，跟随确认32。第22根也可能输出相反方向pivot_protected，因为同一根收盘越过另一组早已确认的结构。该事件表示另一方向获得保护地位，不代表MTR已经确认。trend快照与mtr_phase是分开的观察，不能把trend翻转自动当作反转交易许可。

## Microgap

microgap采用三棒影线非重叠定义。上行时第t根low高于第t-2根high并满足最小ATR宽度，下行对称。gap区间固定，不等同于隔夜开盘跳空，也没有实现所有实体gap、收盘gap和突破边界缺口。之后按最深触及量记录remaining，只可减小，输出部分填补、填满或过期事件。当前bar先更新已有gap再创建新gap，创建bar不自我填补。

## 验证与未覆盖

独立-I脚本验证所有前缀一致性、未来suffix扰动不改过去、pivot交替与确认延迟、protected延迟、严格MTR阶段、镜像long/short、失效、过期、gap填补、等高平盘、单边趋势、空数据和参数校验。主代理也已独立读源并重跑通过。

尚未加入真实视频逐根标注验收、趋势线break、未确认极点测试变体、多尺度结构、wedge三推、triangle五腿和晚期旗形标签。没有用三个高点直接声称楔形，也没有用当前观察层改善收益的证据。H1/H2由独立video_entries模块负责，本模块不重复定义计数。
