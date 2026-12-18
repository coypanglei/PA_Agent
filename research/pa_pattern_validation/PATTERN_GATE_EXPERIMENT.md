# 形态规则闸门实验报告（v064 + pattern_gate）

生成时间：2026-12-18（北京时间）。离线回测，不连 MT5、不调 LLM、不改实盘配置。

## 0. 结论

| 项 | 结果 |
|---|---|
| 候选闸门 | 拦截「R-DT-01 不适用 且 R-WG-01 满足」的 setup |
| 基线（v064，2009-01..2026-12） | 1052 笔 / 255.86R / 期望 0.243R |
| 开闸门后 | 1024 笔 / 261.36R / 期望 0.255R（**+5.50R**） |
| 被拦截 | 30 笔，合计 −4.00R，期望 −0.133R（failed_breakout 13 笔 −4.24R；range_fade 17 笔 +0.24R） |
| 分段 | 2009-2023：+4.36R；2024-2026：+2.07R（两段都为正） |
| 参数平台（30 组） | 18 组为正、12 组为负；默认参数 +5.5R，最好 +11.4R |
| 其他品种 | NAS100 +2.09R、US500 +5.70R（两者基线本身是负期望）；XAGUSD −0.20R |
| Bootstrap | 被拦交易均值 95% CI [−0.481, +0.259]，P(≥0)=0.229；周度配对 +0.0131R/周，P(≤0)=0.152 |

**判断**：方向一致、分段同号、平台多数为正，但**统计上不显著**（30 笔、CI 跨 0）。
这是一个**弱正向的候选过滤器**，不是已验证的收益来源。是否启用要按项目的上线标准另行决定，
并且它只作用于 v064 的 range_fade / failed_breakout 两类 setup。

## 1. 为什么是这个组合

先对 v064 基线的 1052 笔逐笔在信号 K 上算规则台账（形态规则 + 程序特征规则），
再按状态分组看期望。**单独剔除任何一条规则状态都是亏的**（这些子集本身正期望），
只有「R-DT-01 不适用（窗口内没有双顶结构）+ R-WG-01 满足（楔形/三角代理成立）」
这个组合是负期望，而且在前半段/后半段同为负。

直观解释：没有双顶结构、又处在楔形/三角收敛里时，range_fade / failed_breakout
的逆势 fade 更容易被收敛后的突破打掉（视频 E16/E28：三角形收敛后方向五五开，
楔形里逆势刮头皮风险高）。

## 2. 实现

- 新增 `pa_engine/setups/pattern_gate.py`：`PatternRuleGate`，按 `params.pattern_gate.block`
  列表拦截。每条 block 用 `+` 连接 AND 条件，`:side` 可加方向后缀；规则在信号 K 前缀上
  因果计算（`pa_engine.features.pattern_rules.evaluate_pattern_rules`）。
- `pa_engine/config.py`：`PatternGateParams`（enabled / block / lookback / swing_n / tol_atr），默认关闭。
- `pa_engine/llm/bundle.py`：启用时把 gate 加入 filters。
- 测试：`tests/engine/test_pattern_gate.py` 5 项通过。

## 3. 复现

```bash
cd PA_Agent
python tools/eng_backtest.py --params v064 --period '2009-01-01..2026-12-10' \
  --set pattern_gate.enabled=true \
  --set 'pattern_gate.block=["R-DT-01:not_applicable+R-WG-01:satisfied"]'
```

注意：CLI 的 `--set` 会把冒号带进 run_id（Windows 下目录名非法），所以批量实验脚本
直接用 `pa_engine.backtest.api.backtest(..., save=False)`。脚本在
`research/pa_pattern_validation/exp_pattern_gate_*.py`。

## 4. 注意事项

- **多重比较**：本次筛了约 30 个规则状态组合 + 30 组参数，+5.5R 很可能部分来自选择偏差。
- **样本量小**：被拦 30 笔，CI 宽，不能声称已证明。
- **其他品种**：NAS100/US500 的基线本身是负期望（+6.57R / −18.97R），闸门只让它们变好一点，
  不代表可交易；XAGUSD 基本无变化。
- **不改实盘**：v065 未生成；`pattern_gate` 默认关闭，只有显式开启才生效。

## 5. 测试状态

- 新增 `tests/engine/test_pattern_gate.py`：5 项通过。
- 与规则台账相关的测试：`test_pattern_rules.py`（4）、`test_patterns.py`（5）、`test_features.py`（6）、
  `test_feature_rules.py`（6）、`test_pattern_gate.py`（5）—— 全部通过。
- `tests/engine` 全量有 3 项既有失败（`test_incremental_sync_asks_only_for_new_bars`、
  `test_usd_event_blackout_days`、`test_money_values_each_part_at_its_own_exit`），
  已用 git stash 去掉本次改动复跑确认 **与本次改动无关**（是仓库既有问题/环境依赖）。
- 未改动实盘配置、未触发 live 引擎、未调用 LLM。

