# 图例事件约束与人工 OHLC 测试

## 设计与边界

本次只新增 [chart_cases.json](<chart_cases.json>)、[test_chart_cases.py](<test_chart_cases.py>) 和本文。不修改生产模块、既有复盘、字幕或旧报告。

设计先向主代理发送，再实现。先读四集复盘和关键原始 OCR 行，记录可辨的 bar 角色与条件，再编写满足这些约束的人工 OHLC。人工值以任意单位表达，全部由人造定，既非原片价格，也不构成精确 OHLC 重建。一个满足约束的序列只能证明该序列上的算法行为，不能证明所有满足约束的序列都相同。

数据分为来源、约束和执行三个层次。每个 fixture 保存原始行号、名义视频秒数、复盘定位、未观测值和断言。执行使用真实的 annotate_attempts、annotate_structure 和 build_management_plan，未写替代计数器。

视频 bar 标签、Python 本地 i 和人工时间戳分别存储。算法只接收人工序列与人工背景，不接收视频映射。测试删除全部映射后比较输出，并验证 local i=2 对应视频28、reference i=1 对应视频27。

## 逐项证据及结果范围

| 案例 | 原始定位 | 人工运行断言 | 验证边界 |
|---|---|---|---|
| E19 27信号、28 H1、29停顿 | [E19 L161–182](<video_transcripts/E19.jsonl#L161-L182>)，160–181秒 | 27阴、28阳且越27高，28触发第一次，29不越28并停顿 | 27→28→29局部关系 |
| E19 34阴线候选、条件触发 | [E19 L175–218](<video_transcripts/E19.jsonl#L175-L218>)，174–217秒 | 34收盘是第二次候选，人工下一根越高才触发第二次 | 字幕只说下一根，视频编号保留null，不标35 |
| E19 34候选未触发反例 | 同上 | 人工下一根未越34高，不产生H2 trigger，候选过期 | 未触发分支是人工反事实，非原图事实 |
| E19 连续越高反例 | [E19 L148–174](<video_transcripts/E19.jsonl#L148-L174>)，147–173秒 | 连续三个严格越高只计一次，不数成H1/H2/H3 | 通用规则实验，所有视频编号null |
| E19 阴线突破根 | [E19 L155–158](<video_transcripts/E19.jsonl#L155-L158>)，154–157秒 | 人工阴线high越前high仍计attempt | 定义中未限定颜色，未声称原图有此编号阴线 |
| E14 38保护升级 | [E14 L545–580](<video_transcripts/E14.jsonl#L545-L580>)，544–579秒 | 38处不提前保护，在人工40创新高后保护38，管理指令下一本地根才生效 | OCR合说39/40，选择40为一种合成实现，未证明唯一确认根 |
| E31 MTR分阶段 | [E31 L100–145](<video_transcripts/E31.jsonl#L100-L145>)，99–144秒 | 人工本地22 armed、26 test、31 opposite break、32 confirmed，所有阶段严格后于前阶段 | 本地代理时序通过。原图52 setup、57确认仍unverified并skip |
| E24 重要与次要 | [E24 L660–711](<video_transcripts/E24.jsonl#L660-L711>)，659–710秒；[L737–760](<video_transcripts/E24.jsonl#L737-L760>)，736–759秒 | 保存6入场/2初止损、11→12重要、23→24次要、不可过早保本 | evidence-only且skip，未把证据登记算成执行通过 |

复盘交叉定位包括 [E19 L21–37](<episode_reviews/E19.md#L21-L37>)、[E14 L19](<episode_reviews/E14.md#L19>)、[E24 L20–21](<episode_reviews/E24.md#L20-L21>) 和 [E31 L20–21](<episode_reviews/E31.md#L20-L21>)。E31另一个示意图在52确认，不能与真实图的52 setup/57确认混用。

### 压缩序列的适用范围

E19首个本地行带22标签，只为人工前高背景种子。原图23–26缺失，本地22→27不能当作原图紧邻关系。断言针对27→28→29及明确的局部条件。E14含人工warmup与人工pivot确认行，原图34–37及39未逐根复建，33→38也不代表原图相邻。注册表逐fixture的 unobserved_values 和 sequence_semantics 明确记录这些缺口。视频标签仅帮助查证角色，不能用本地序列长度推断视频的恢复腿长或原始计数历史。

E19 27/28/29有主代理直接看图的补充核对。记录其报告的图片SHA-256和三条肉眼相对关系，未将像素换算价格。图像为主代理直接查看的 [E19 175秒截图](<../../../notes/E19/screenshots_hd/shot_0255_tile035.jpg>)，位于repo外的workspace资料目录。chart-replay未直接看该图，注册表明确记录观察者归属。该核对使用了字幕序列先验，不能称盲测。其他条目只有本次读取的OCR证据，未独立听音频。

### 未验证项

E31结构模块使用保护结构突破代理，缺少原图趋势线和52 setup探测器，因此MTR本地时序通过不能提升为原图52→57通过。E24未验证重要/次要新高幅度分类。两项均保留unverified跳过测试。

OCR时间来自fps输出名义sample_time，未采集源帧精确PTS，一秒采样可能漏字幕。原始价格、真实tick、盘中路径、成交、原图时间轴、成交量均未观测。34之后是否实际成交及视频编号均不补造。

## 独立执行

在真实repo根目录运行下面命令。Windows本次使用DSH内置Python，因为系统python命令不可用。

~~~bash
/c/Users/Administrator/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe -I -B research/pa_rebuild_v2/test_chart_cases.py
~~~

测试通过文件路径加载price_action子模块到隔离包名，不运行工程包初始化，不加载conftest、settings、live，不调用网络或交易服务。依赖仅Python标准库、pandas与numpy及被测研究模块。-I使用隔离模式，-B禁止写入字节码。

研究参数集中记录于 [chart_cases.json](<chart_cases.json>) 的 research_parameters。tick=.1、趋势方向、anchor=90、特征周期2、ATR/pivot阈值和人工1小时索引均为实验输入。合成序列曾因不满足所写不等式而修改人工值，事件时序预期保留。空前缀DataFrame只忽略空表dtype差异，非空事件、signal与结构前缀仍逐值比较。

## 本次执行结果

14个unittest方法中12个通过，2个明确skip为unverified，exit code为0。运行5个E19人工fixture、1个E14人工fixture和1个E31人工proxy，另有1个E24 evidence-only登记。每个可执行fixture检查全部非空历史前缀，34触发/未触发两个分支在共同决策bar之前输出相同。

上述数量是测试与登记数量，不是课程覆盖率、原图复原率或策略收益验证。没有原片精确OHLC回放通过的声明，亦未执行回测或live。
