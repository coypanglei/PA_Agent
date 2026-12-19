# 机会空间约束独立变体

新增[qualified.py](<../../pa_engine/price_action/qualified.py>)提供run_qualified(frame, ReconstructedConfig, OpportunityConfig)。它复用多尺度背景、原片H2候选、管理计划与真实次根执行，在提交订单前以[机会观察器](<OPPORTUNITY_AUDIT.md>)筛选计划已知空间。原冻结run_reconstructed及其全历史结果没有改变。

所有候选继续保留。非H2候选仍按原原因拒绝，H2的机会空间不足或未知单独用OPPORTUNITY原因记录。通过的订单成交后仍可能跳空超风险，不会用触发棒价格事后拒绝。每笔信号与交易证据附上信号收盘时的空间审计。

保守变体要求当前管理路径为多尺度context+managed。机会未知则拒绝，这是一项新的研究选择，并非课程说所有未知目标都不能做。默认最小0.5R、20棒均幅和一根均幅的空间均明确为研究参数，不能泛化为所有课程setup的硬门槛。

[test_qualified.py](<test_qualified.py>)6项测试（含公共与缓存路径精确一致）与[test_opportunity.py](<test_opportunity.py>)6项通过，包含真实非空候选、所有候选保留、前缀/未来扰动、成本与未知原因。本变体现已完成[真实行情冻结验证](<QUALIFIED_VALIDATION.md>)，基础3573笔/-173.75R、双倍3340笔/-280.17R，1万1%复利均大幅亏损，不支持上线。冻结方案与独立核对见[第三轮记录](<ROUND3_PLAN.md>)，[独立复核](<QUALIFIED_REVIEW.md>)11项已全部通过，没有expectedFailure。包含真实非空成交及跳空超计划风险仍成交的反例，未只使用全拒绝样本。journal保留原E19尝试资格，最终机会资格以signal审计与status_reason为准。
