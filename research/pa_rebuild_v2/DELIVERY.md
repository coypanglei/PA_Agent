# PA 独立策略重建交付

## 应如何理解本交付

本次交付独立无LLM离线策略、规则来源证据、测试及真实行情研究结果。不能称为全部PA教学的精确量化复现，也没有找到可上线的盈利策略。用户要求的规则与视频理解差距已明确披露，尚未逐段收听音频或重建所有图表OHLC，不能宣称完整看懂全部音画。

## 原始要求核查

[独立交付核查](<ACCEPTANCE_AUDIT.md>)把代码与证据交付、部分完成及实质未完成逐项分开。当前可以交付研究实现，但逐段音画核验、图例忠实度测量、真正未见行情验证和公平同执行旧策略对照尚未完成，不将其写成已完成。盈利与全部形态覆盖不是追加的硬验收条件，负结果也不自动证明原始目标全部达成。

## 新旧比较的实施边界

[候选级共同执行方案](<COMMON_EXECUTION_PLAN.md>)保留了新执行器候选消融。另新增更贴近用户目标的[旧v064原引擎PA增量pilot](<LEGACY_PA_PILOT.md>)。v064本身确为无LLM确定性策略。除早期方向veto pilot外，新增[final6全历史矩阵](<legacy_pa_rule_matrix_final6_010/summary.json>)使用原Engine/SimBroker和账户、M1、重入链，分别测试方向许可、结构障碍目标、成本后空间、阶段风险及区间中点runner退出；并单独对照用户要求0.1 spread和0.2成本压力。全规则报告见[LEGACY_PA_RULE_FAMILIES.md](<LEGACY_PA_RULE_FAMILIES.md>)。旧 SimBroker 的 scaled trail 仍会使用未收盘 M15 当前 ATR，因此“沿用完整旧引擎”保证的是同一分支执行语义，不代表因果无前视或与MT5实盘完全一致。窗口短且回顾性，不是实盘或盲测盈利证明。三条逐候选PA拦截理由、结构确认bar和源哈希见最终收据。

## 多条PA规则对原策略的全历史消融

[PA规则族报告](<LEGACY_PA_RULE_FAMILIES.md>)不是新策略与老策略擂台，而是原v064完整账户执行链分别加结构目标、空间准入、风险预算规则，并已试接 E19 第二次入场新 setup；其严格兼容与原生止损实验见[E19新setup审计](<E19_NATIVE_LEGACY_TEST.md>)。严格臂全历史仅新增3笔且R下降；原生止损臂虽新增1112笔原生交易，全历史仍R下降，不能称盈利优化。结构目标410次修改，原成交集合不变；空间门拒绝98/1878候选；阶段风险为1878候选写入乘数并由原仓位模型执行。方向许可拒绝232候选。每臂source hash、逐笔和decision ledger见[final2](<legacy_pa_rule_matrix_final2/summary.json>)。全历史是已查看过的回顾性样本，旧scaled trail仍有未收盘ATR问题；cash结果是trade-level估算，不构成实盘或未见数据保证。各单规则均没有无条件改善基线的证据。

## 可机器核查的来源索引

[33集规则追溯导航](<RULE_TRACEABILITY.md>)与[详细JSON](<rule_traceability.json>)连接逐集审阅、原始OCR行、概念、当前模块和测试，区分有限明确实现、量化代理、观察事件和未实现。4项完整性测试通过，只证明路径与锚点有效，不量化语义正确率或完整覆盖率。

## 四个主要入口

1. [PA体系综述](<PA_SYSTEM.md>)将市场背景、结构、力量、机会、信号、触发、风险和退出串成体系，教学概率与程序实测分开。
2. [规则差距](<RULE_GAPS.md>)记录实现代理、原片限定和未覆盖内容，原图可运行约束见[图例案例](<CHART_CASES.md>)。
3. [最终资格策略验证](<QUALIFIED_VALIDATION.md>)保留三组固定风险、两组复利、完整源哈希和真实成本假设。
4. [截图时间核查页](<screenshot_alignment.html>)可搜索462张原故事板图与旧时间高清图对照，436个候选时间、26黑填充，411张有效图有静态或重复画面歧义。

## 文件完整性

[交付文件清单](<delivery_manifest.json>)记录独立研究源、报告及关键验证收据的路径、字节数和SHA-256，不包含应用设置、秘密、本地视频或原始行情。清单不宣称总目标已完成，新增文件后需重新生成。

## 已实际实现

[独立策略包](<../../pa_engine/price_action/__init__.py>)不依赖旧应用或LLM。原片[H1/H2候选与实际尝试](<../../pa_engine/price_action/video_entries.py>)、[多尺度背景](<../../pa_engine/price_action/context.py>)、[确认结构](<../../pa_engine/price_action/structural.py>)、[结构管理](<../../pa_engine/price_action/managed_execution.py>)、[次根执行](<../../pa_engine/price_action/execution.py>)和[已知空间资格](<../../pa_engine/price_action/qualified.py>)都有独立规则与测试。所有候选和拒绝原因保留，不把未来触发回填成过去已知信号。

主要研究入口为run_qualified，另保留run_reconstructed和更早代理作为对照。MTR事件仍主要用于观察及已有持仓退出，不生成完整反转新入场。楔形、扩张三角、最终旗形完整交易未实现。没有用旧三个极值detector直接冒称所有形态。

## 实际表现

黄金M15共421701根，2009至2026，历史多次使用，所以全部称回顾性切分。成本按缺失报价地板和固定训练ATR滑点假设，约99.74%点差缺失或零。没有佣金、融资费、保证金和真实逐tick撮合。

| 最终研究方案 | 交易数 | 总R | 每笔平均R | PF |
|---|---:|---:|---:|---:|
| 多尺度结构管理基线 | 10482 | -265.91 | -0.02537 | 0.868 |
| 资格基础费用 | 3573 | -173.75 | -0.04863 | 0.846 |
| 资格双倍费用 | 3340 | -280.17 | -0.08388 | 0.745 |

基础费用资格版减少总亏损伴随交易和暴露减少，每笔期望反而更差。1万/1%复利基础终值1582.90，平仓净值最大回撤86.16%；双倍终值552.77，回撤94.92%。测试段资格相对亏损基线的配对区间跨零。当前不具备上线依据。

[独立核对](<qualified_verification.json>)复算五组笔数、总R、复利终值和回撤，20项源码与6项旧输入哈希核对通过。基线10482笔所有数值与时间逐笔精确复现。原结构和[等价快版](<STRUCTURAL_FAST.md>)分别保留，快版只优化计算，默认生产实现未替换。

## 如何本地复现

从仓库根执行，Python环境需现有numpy、pandas及parquet依赖。费用参数是本研究假设。输出目录必须不存在。

```bash
python -I research/pa_rebuild_v2/run_strategy.py data/history/XAUUSD_M15.parquet research/pa_rebuild_v2/new_run --mode qualified --tick-size 0.01 --point 0.01 --spread-floor 0.20 --slippage 0.029318859692205983 --bar-minutes 15 --equity 10000 --risk-fraction 0.01 --close-at-end
python -I research/pa_rebuild_v2/run_checks.py
python -I research/pa_rebuild_v2/verify_qualified_results.py
```

[命令入口](<run_strategy.py>)只做离线研究，不读取应用设置或下单服务。[隔离检查收据](<checks_latest.json>)保留测试脚本和生产哈希。两个原图未验证项明确skip，不能作为已对齐案例。

## 保留的局限与决定

33集逐秒画面OCR共32125样本，由协作代理逐集完整阅读并形成33份审阅。主代理核查关键原片画面、代码、测试及整合结果，不声称亲听全部原片。OCR可能漏字和误识，名义fps秒数不是源帧精确PTS。旧33份DOCX没有覆盖重写，时间提案与原图对照独立保留。

快慢ATR尺度、固定确认容差、unknown空间拒绝、远端10R和全仓退出均为研究选择，不是所有课程setup的通用规则。未来MAE未用于入场。当前没有前向未见行情证据。

[旧引擎审计](<EXECUTION_AUDIT.md>)发现盘中读取当前主周期最终ATR的问题，延迟实验只修那一处，不宣称旧系统已全面修复。新旧执行模型、费用与时段不同，不能当完全公平同执行比较。

工作分支pa-rebuild-v2，所有新修改目前只在本地，未提交或推送。原有运行策略、设置和调度未切换。排查抽帧时曾在7处增加当前用户文件权限，备份及恢复命令位于工作区ocr_permission_recovery，尚未恢复。随后通过只读内存管道完成取证，未再写帧绕过失败。

本交付的价值是可追溯、可执行且可复核的研究基础，以及诚实的失败和差距清单，不能替代后续原片音画校核、真实图例标注与新行情验证。
