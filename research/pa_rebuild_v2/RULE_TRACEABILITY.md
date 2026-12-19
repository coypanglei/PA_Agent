# 逐集规则追溯导航

详细映射见 [rule_traceability.json](<rule_traceability.json>)。索引按33份逐集review逐项归纳，串联原始OCR、概念与现行代码/测试。它记录研究覆盖边界，不给出覆盖百分比。

## 状态含义

- `exact_limited`：文字规则的有限部分有明确实现，明确边界仍适用。
- `proxy`：代码用量化代理表达相近概念，不能称课程定义的完整复现。
- `observation_only`：只输出结构/背景观察事件，不授权完整交易。
- `unimplemented`：当前模块没有相应概念实现。

每集记录review路径、主概念、可核实OCR行范围以及当前模块和测试。无确切原始行锚点的review保留空范围与原因。JSON的全局限制标明 `audio_verified=false`、`precise_chart_ohlc=false` 与 `author_probability_non_empirical=true`。

## 集数导航

| 集 | 主题 | 集 | 主题 | 集 | 主题 |
|---|---|---|---|---|---|
| [E01](<episode_reviews/E01.md>) | K线形态与背景 | [E12](<episode_reviews/E12.md>) | 假突破与陷阱 | [E23](<episode_reviews/E23.md>) | 小回调趋势与缺口 |
| [E02](<episode_reviews/E02.md>) | 趋势、结构与H1/H2 | [E13](<episode_reviews/E13.md>) | 突破测试与目标 | [E24](<episode_reviews/E24.md>) | 窄通道执行 |
| [E03](<episode_reviews/E03.md>) | Setup、订单与风险 | [E14](<episode_reviews/E14.md>) | 突破执行与结构管理 | [E25](<episode_reviews/E25.md>) | 通道结局 |
| [E04](<episode_reviews/E04.md>) | 背景优先与买卖压 | [E15](<episode_reviews/E15.md>) | 缺口与保留 | [E26](<episode_reviews/E26.md>) | 宽通道管理 |
| [E05](<episode_reviews/E05.md>) | 支撑阻力区域 | [E16](<episode_reviews/E16.md>) | 三角形与中性背景 | [E27](<episode_reviews/E27.md>) | 主要趋势反转 |
| [E06](<episode_reviews/E06.md>) | 多尺度价位 | [E17](<episode_reviews/E17.md>) | 窄区间与铁丝网 | [E28](<episode_reviews/E28.md>) | 楔形与三推 |
| [E07](<episode_reviews/E07.md>) | 区间辨认与时间尺度 | [E18](<episode_reviews/E18.md>) | 尖峰、通道与周期 | [E29](<episode_reviews/E29.md>) | 楔形续篇 |
| [E08](<episode_reviews/E08.md>) | 区间交易与陷阱 | [E19](<episode_reviews/E19.md>) | 牛旗、熊旗与尝试计数 | [E30](<episode_reviews/E30.md>) | 最终旗形 |
| [E09](<episode_reviews/E09.md>) | 区间订单与失效 | [E20](<episode_reviews/E20.md>) | 旗形续段与方向 | [E31](<episode_reviews/E31.md>) | 主要趋势反转时序 |
| [E10](<episode_reviews/E10.md>) | 突破、背景与跟随 | [E21](<episode_reviews/E21.md>) | 通道与层级 | [E32](<episode_reviews/E32.md>) | 双顶双底 |
| [E11](<episode_reviews/E11.md>) | 突破强弱与第二段 | [E22](<episode_reviews/E22.md>) | 窄通道与回调 | [E33](<episode_reviews/E33.md>) | 交易者纪律与概率 |

## 复核范围

本映射参考 [PA_SYSTEM.md](<PA_SYSTEM.md>)、[RULE_GAPS.md](<RULE_GAPS.md>)及qualified、context、structural、video-entry、gap、managed-execution等实际模块与测试。后续体系演进会改变实现状态，需以生产源和规则契约复核。条目不主张心理、订单流、概率或图形结构可由OCR/OHLC完全观察。
运行完整性检查使用 `python -I research/pa_rebuild_v2/test_rule_traceability.py`。测试只使用标准库读取本地索引、review和OCR，不导入策略、settings或live，不运行回测。
