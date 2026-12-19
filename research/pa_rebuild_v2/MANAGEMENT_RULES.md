# 独立结构管理研究契约

## API 与接入范围

[managed_execution.py](<../../pa_engine/price_action/managed_execution.py>) 提供 frozen ManagementConfig、新的 build_management_plan(frame, context=None, structure=None, config=None) 与 execute_managed(features, signals, config, context=None, structure=None, close_at_end=False)。返回值与共享 execute 一致，为 trades、signals、summary 三元组。配置通过 pa_config 保存已有 PAConfig，mode 为 managed 或 fixed。

planner 本身只产生指令。主代理负责给 [execution.py](<../../pa_engine/price_action/execution.py>) 增加可选 management_plan hook，wrapper 复用同一撮合循环，没有复制冻结执行器。本次新增文件作者仅编辑自己的三个新文件。

## 指令与时钟

每根输入 bar 对应一行，输出 index 与输入完全相同。available_bar=i 与 effective_bar=i+1 使用位置编号。正式 instructions 字典按 1 和 -1 存多空指令，字段为 stop、target、exit_next、reason、source_event_ids。另保留 stop_event_ids、target_event_ids、exit_event_ids 以及 long_/short_ 展开列供审计。

所有价格指令采用 bid 坐标。空头执行器在决策闭棒按当棒 spread 转 ask 止损与目标。指令只能在收盘决定，下一根生效。止损只收紧，不能因本根已跌过新止损而追溯本根成交。闭棒时已走过障碍的获利限价改为下一开盘离场，不以历史障碍价补成交。target=None 表示下一根恢复原始远端目标，防止转回窄通道后继续使用旧区间障碍。

## 重要保护点

仅接受结构模块的当根事件，不读未来最后快照。pivot_confirmed 必须先于 pivot_protected，后者必须引用已知的原方向极点与后续反向 pivot，且保护确认发生在反向 pivot 确认之后。保护价必须与被引用 pivot 相同，不允许把极点发生时刻当确认时刻。

现有结构层只要求收盘穿越，管理层另要求研究定义的强突破。默认实体占全棒至少0.60，顺向收盘位置至少0.75，突破前确认极点超过0.10个被保护 pivot ATR。若保护事件当棒较弱，等待后来满足条件的闭棒才发布保护止损。缓冲默认0.10个 pivot ATR。每方向只保留最新结构层保护候选，匹配结构层单一当前保护语义，防止旧弱候选被后来强棒重新授予资格。已发布止损只可收紧，保护结构破坏后清零，再次形成趋势时可从较低的新多头保护或较高的新空头保护重建，个别持仓仍由执行器禁止放松。每根至多扫描两个候选，整体为 O(n)，不做隐式缓存。

以上阈值均为研究假设。单尺度结构、强棒量化与课程“重要”的语义仍需逐根图例校准。没有每棒 low/high 跟踪，没有见浮盈移保本，也没有使用入场后未来最大不利波动选择目标。

## 阶段管理

context 支持 phase 或 background，包括 range、broad_channel、narrow_channel、breakout、transition，另接受 narrow/broad 别名。若 context 缺省，只用 features 自带阶段，否则视为 transition。

range 与 broad_channel 支持 obstacle_long 和 obstacle_short。在未显式提供障碍时，使用 context.evidence.range_bounds 的对边。仍没有障碍时，接受 evidence.last_slow_high 或 last_slow_low 中已确认且位于当前收盘顺向前方的 pivot，要求 confirmed_bar<=当前bar，并保留其 event_id。障碍必须是当根收盘已经知道的有限价位。来源可用 obstacle_event_ids 显式传入。缺少外部来源时生成 MANAGEMENT.OBSTACLE.side.bar 本地决策编号，延后确认强突破生成 MANAGEMENT.STRONG_PROTECTION.side.bar，编号明确区分结构事件与管理决策，不伪称外部结构证据。障碍限价下一根起可成交，窄通道与突破阶段不发布该障碍目标。

protected_structure_break 为保护前提失效，发布 next-open 退出。结构模块的 mtr_opposite_break 或 mtr_candidate_confirmed 还需当棒反向强棒，发布反向强突破退出。这些规则不把任意反向单棒当趋势反转，不自动反手。

## 执行与固定目标对照

managed 与 fixed 均复制 signals，将远端 fallback 目标设为 entry + side × abs(entry-stop) × remote_target_r，默认10R。两分支不改信号初始 stop、入场与风险参数，采用同一远端目标、单位数和计划风险现金口径。fixed 不传管理计划，作为固定远端目标对照。10R 属研究选择，尚无收益优越性结论。

wrapper 将 fill_risk_policy 明确设为 resting_stop，关闭旧的逐棒 trail_structure 与 opposite_strong 开关。挂单跳空后按真实可成交价格入场，保留原始单位数与 R 分母，亏损允许超过1R。spread、slippage、双边佣金、保守 fill-bar stop、到期、结构撤单、每日损失保护、持仓时限和 end-of-data 平仓仍由同一共享执行器负责。

管理事件由共享 hook 复制记录至每笔 evidence.management_events，保留决策 bar、生效 bar、方向、原因与来源 event ids。它记录的是该笔实际接收的管理指令，不能以记录替代真实成交事件。无管理退出的固定 fallback、初始止损、成本风控和期限退出可没有结构 event id，退出依据由 exit_reason 与原 signal_id 追踪。

## 测试与限制

[test_managed_execution.py](<test_managed_execution.py>) 以独立 unittest 脚本加载指定模块，运行 python -I research/pa_rebuild_v2/test_managed_execution.py，不导入包入口、conftest 或 settings，不访问 live，不安装依赖。

覆盖所有前缀、未来 suffix 扰动、确认与下一棒生效时钟、弱突破等待、禁止逐棒 trailing、阶段障碍、多空镜像、退出下一开盘、原始 size/R、成本与不利跳空亏损超过1R、挂单到期、结构撤单和期末平仓。

本阶段实现全仓管理，未实现 partial、加仓、多层结构树、自动趋势线、晚期高潮、多条结束理由评分、未到目标提前反转止盈或视频真实图逐根验收。不声称课程复现完整，也未据此宣称收益改善。

## 依据

规则来源为 [STRUCTURAL_RULES](<STRUCTURAL_RULES.md>)、[E14审阅](<episode_reviews/E14.md>)、[E24审阅](<episode_reviews/E24.md>)、[E26审阅](<episode_reviews/E26.md>)、[E31审阅](<episode_reviews/E31.md>) 及 [PA_SYSTEM退出段](<PA_SYSTEM.md#L128-L147>)。审阅材料是 OCR 归纳，未在本任务重新核验音频或逐帧图形。
