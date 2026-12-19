# 跨电脑继续研究说明

当前分支：`pa-rebuild-v2`。

已推送内容包含：PA 规则源码、原 v064 引擎研究脚本、中文报告、测试与小型验证收据。大体积逐笔 CSV/JSONL、视频文件、日志、本地配置和原始数据保留在本机并由研究目录 .gitignore 排除。换电脑后先执行：

```bash
git clone git@github.com:coypanglei/PA_Agent.git
cd PA_Agent
git checkout pa-rebuild-v2
```

研究结论请先读 [PA_DEFINITION_VALIDATION_SUMMARY.md](research/pa_rebuild_v2/PA_DEFINITION_VALIDATION_SUMMARY.md)。当前原 v064 基线为 1051 笔、+254.827752R；新增连续突破跟随后收回候选在冻结突破前 zone 边界后为 1212 笔、+269.817873R，但平仓权益最大百分比回撤为 13.65%，高于基线 8.64%，不应直接切换生产。

主要续研入口：
- [PA_FROZEN_FOLLOWED_AUDIT.md](research/pa_rebuild_v2/PA_FROZEN_FOLLOWED_AUDIT.md)：冻结边界候选与分段/压力结果。
- [PA_FOLLOWED_FILTER_ABLATION.md](research/pa_rebuild_v2/PA_FOLLOWED_FILTER_ABLATION.md)：旧六过滤器四组及逐条消融。
- [PA_FROZEN_RISK_ATTRIBUTION.md](research/pa_rebuild_v2/PA_FROZEN_RISK_ATTRIBUTION.md)：回撤口径和风险区间归因。
- [SETUP_COMBINATIONS.md](research/pa_rebuild_v2/SETUP_COMBINATIONS.md)：31 个原生 setup 组合结果。
- [run_frozen_followed_trials.py](research/pa_rebuild_v2/run_frozen_followed_trials.py)：冻结突破前 zone 的研究 runner。

生产参数、原 setup 扫描器和原 Engine/SimBroker 没有被本研究切换。大结果文件需要在新电脑重新准备数据后重跑，不能仅凭小型 JSON 收据重建逐笔 CSV。
