# 形态规则复现与对齐报告（价格行为学视频 → 本地数据验证）

生成时间：2026-12-18（北京时间）。范围：仅离线验证，不改实盘、不连 MT5、不调用 LLM。

## 0. 结论摘要

| 项目 | 结果 |
|---|---|
| 双顶/双底检测器（放宽定义 + 颈线 + 等距目标） | 已实现，因果（只用确认前数据），单元测试通过 |
| 颈线跌破后到达等距目标率（XAUUSD M15，40 根内） | **69.5%**（VOL 零模型 69.8%） |
| 跌破后回踩颈线率 | **92.3%** |
| 样本内 / 样本外（时间对半） | 69.4% / 69.5%，稳定但**与零模型无差** |
| 跨品种稳健性（NAS100/US500/XAGUSD/EURUSD/GBPUSD/USDJPY） | 66–70%，与各自零模型持平 |
| 突破测试（收盘突破前 20 根极值后回测） | 回测率 85.9%；回测后延续 85.7%（零模型 86.9%） |
| 与 LLM 记录对齐（154 条 XAUUSD 15m） | LLM 标 43 条，检测器命中 30 条；recall 0.70，precision 0.33 |
| 参数扫描最优 | swing_n=2, tol=0.8 ATR, 窗口 10 根 → recall 0.77, precision 0.38, F1 0.51 |

**一句话**：视频里的双顶/双底规则可以**确定性复现**，检测器与 LLM 标注有合理重叠；
但按这些规则量出的等距目标命中率与随机镜像零模型几乎相同 —— **形态定义本身不构成方向性优势**，
这与项目已有研究（`PA_市场规律总结.md`：双顶双底无超额、等腿无峰值）一致。
形态标签的价值在**结构定位与止损/目标参考**，不在预测方向。

## 1. 复现的规则（来自视频）

- **E32 双顶和双底**：定义放宽（两高点不必等高，略高/略低/一样高）；颈线=中间回调低点；
  收盘跌破颈线才确认；等距目标 = 颈线 −（高点 − 颈线）；顺势回调里的小双顶/小双底是旗形/H2·L2；
  失效 = 第二高点被收盘突破。
- **E13/E31 等距目标**：突破测试后回踩突破位；等距目标三种量法；破位点变支撑阻力。
- **E16 三角形**：三推、四种形态、横 20 根后接近五五开、扩张三角形新高卖新低买。
- **E19 牛旗熊旗**：H1–H4 计数、两段式回调、双底牛旗。
- **E28/E29 楔形**：三推收敛、楔形回撤 vs 反转、不创新低变体。

## 2. 方法

- 数据：`PA_Agent/data/history/XAUUSD_M15.parquet`（421,701 根，2009-03 至 2026-12）。
  稳健性用 NAS100、US500、XAGUSD、EURUSD、GBPUSD、USDJPY 的 M15。
- 特征：复用引擎 `compute_features`（ATR14、EMA20、swing pivot、always_in、regime）。
- 检测器：`pa_engine/features/patterns.py`（新增）。
  - `detect_double_patterns`：两个同类型 swing pivot 价差 ≤ tol×ATR，中间有反向枢轴作颈线；
    第二个枢轴确认后，首个收盘越过颈线的事件；先收盘突破第二极点则失效；目标=等距投射。
  - `detect_breakout_tests`：收盘突破前 N 根极值后，价格回到突破位（±0.15 ATR）算测试。
  - `wedge_triangle_proxy`：最后三个高点/低点的单调性与斜率收敛（仅结构代理）。
- 因果性：所有事件只在确认 K 线之后产出；`test_no_lookahead_detector_prefix` 验证前缀一致性。
- 零模型：VOL（每根 bar 以开盘价为轴随机镜像方向，保留波动聚集）。
- 前后半段：按时间对半切分 IS/OOS。
- 对齐：把 `records/pending` 的 LLM 标注 `double_top_bottom` 与检测器在同一时刻的结果比较
  （记录 K1 时间戳与 parquet 存在 3 小时时差，已对齐修正）。

## 3. 结果

### 3.1 双顶/双底事件与目标

| 指标 | 值 |
|---|---|
| 事件数（XAUUSD M15） | 16,472（双顶 1,224 / 双底 1,045 为主；含不同 swing_n） |
| 颈线已跌破 | 9,379 |
| 40 根内到达等距目标 | 69.5% |
| VOL 零模型 | 69.8% |
| 跌破后回踩颈线 | 92.3% |
| 失效（先收盘破第二极点） | 47.7%（零模型 47.3%） |
| IS / OOS 目标命中 | 69.4% / 69.5% |

按背景（always_in + regime）拆分：trend_up 63.9%、trend_down 62.5%、range 68.9%、transition 71.0%。
趋势背景下的双顶/双底目标命中率反而**略低**（63–64%），与「趋势中双顶底多是旗形」的定性一致，
但差异在误差内，不能当结论。

### 3.2 突破测试

| 指标 | REAL | VOL 零模型 |
|---|---|---|
| 突破数 | 42,090 | 51,944 |
| 回测率 | 85.9% | 87.4% |
| 回测后延续 | 85.7% | 86.9% |

### 3.3 与 LLM 记录对齐

| 参数 | LLM 标 | 检测器标 | 重合 | recall | precision | F1 |
|---|---|---|---|---|---|---|
| swing_n=3, tol=0.5, 窗口 40 | 43 | 91 | 30 | 0.70 | 0.33 | 0.44 |
| swing_n=2, tol=0.8, 窗口 10 | 43 | 87 | 33 | 0.77 | 0.38 | 0.51 |
| swing_n=2, tol=0.3, 窗口 20 | 43 | 59 | 25 | 0.58 | 0.42 | 0.49 |

**偏差原因**：LLM 的 `double_top_bottom` 大量是相邻 2 根的微双顶/微双底（0.02×ATR，
`kline_features` 里的 MDT/MDB），而 swing 检测器抓的是结构化枢轴；两者定义不同，
对齐率不可能 100%。要提升对齐，需要把微双定义并入检测器或在 prompt 中明确区分「微双」与「结构双顶」。

## 4. 对 PA 体系的修改

1. `pa_engine/features/patterns.py`：新增确定性形态检测器（双顶/双底、颈线、等距目标、突破测试、楔形/三角代理）。
2. `tests/engine/test_patterns.py`：新增单元测试（双顶破位与目标、失效、因果性、突破测试、楔形代理）。
3. `prompt_engineering/文件28-双重顶底与微型结构.txt`：新增 §6「视频实证补充」——
   放宽定义、顺势小双顶底=旗形/H2·L2、颈线与等距目标、与程序特征对齐、已知偏差。
4. 本报告与 `validate_patterns.py`、`validate_context.py`、`align_sweep.py`。

## 5. 无法对齐/需要说明的点

- **定义口径不同**：视频强调「不完美双顶双底」，LLM 记录里多数是微双；两者不是同一粒度。
- **等距目标不是优势**：命中率与零模型持平，不能据此提高 `trade_confidence`；
  只能作为 TP 结构参考（文件23 的约束不变）。
- **趋势背景 vs 反转**：数据上 trend 背景下目标命中率略低，但样本量小（trend_up 258、trend_down 192），
  不足以支持「顺势小双顶底必为旗形」的强结论；定性规则保留，定量证据不足。
- **未验证的规则**：三角形「横 20 根五五开」、扩张三角形「新高卖新低买」、楔形「三推」——
  这些需要更复杂的边界拟合，本轮只做了代理检测，未做胜负统计。


## 7. 测试状态

- `tests/engine/test_patterns.py` + `tests/engine/test_features.py`：**11 passed**（含因果性前缀一致性测试）。
- `tests/unit/test_market_features.py` 在本环境收集失败：`ModuleNotFoundError: No module named 'PyQt6'`，
  属环境依赖缺失，与本次改动无关；未安装 PyQt6，故未运行该模块。
- 未改动实盘配置、未触发 live 引擎、未调用 LLM。

## 8. 规则台账化（本轮追加）

- 形态特征输出为 `program_features.pattern_rules`（12 条：R-DT-01..05 / R-DB-01..05 / R-BT-01 / R-WG-01），
  每条含 condition / status / detail / evidence / source，阶段一提示词渲染为「形态规则判定」块。
- 程序特征输出为 `program_features.feature_rules`（7 条：R-BW-01 / R-BO-01 / R-HL-01 / R-SP-01 /
  R-RG-01 / R-MM-01 / R-SC-01），阶段一提示词渲染为「程序特征规则判定」块。
- 规则台账：`docs/rule_registry.md` 新增「形态规则台账」「程序特征规则台账」两节。
- 实现：`pa_engine/features/pattern_rules.py`、`pa_agent/ai/feature_rules.py`；
  适配：`pa_agent/ai/market_features.py`（compute_pattern_rules / render_pattern_rules_block / _feature_rules）。
- 测试：`tests/engine/test_pattern_rules.py`（4）、`tests/unit/test_feature_rules.py`（6），
  与既有 pattern/feature 测试合计 **21 passed**。
- 规则只解释结构，不构成方向性优势（等距目标 69.5% vs 零模型 69.8% 的结论不变）。


## 6. 复现

```bash
cd PA_Agent/research/pa_pattern_validation
python validate_patterns.py      # 双顶/双底目标命中 + 零模型 + 稳健性 + LLM 对齐
python validate_context.py       # 顺势旗形假设 + 突破测试延续
python align_sweep.py            # 对齐参数扫描
```
（需要 `PYTHONPATH` 指向含 pyarrow/pandas 的环境；本机用 bundled Python + `_pydeps`。）
