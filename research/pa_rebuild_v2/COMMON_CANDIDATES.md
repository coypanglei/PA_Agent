# Legacy 主 setup 的独立候选适配器

## 研究边界

本交付只提取 v064 主 setup 的事前候选，属于 retrospective research 消融。生产账户风控、money sizing、同区持仓抑制、挂单替换、多仓及依赖旧退出结果的 limit 重入均未复现。不能称为生产 replica，也不能从旧 trades 或 admitted orders 倒推未成交候选。

[实现](<common_candidates.py>)使用逐 bar 的真实 setup scan。raw 的范围仍受 setup 参数、regime、always_in 与 make_signal 内部几何检查约束，不代表 make_signal 返回 None 以前全部形态事件。为保留 session 拒绝证据，研究扫描在 session 外也执行，session gate 仍位于过滤链之前。

## API

- extract_legacy_main_candidates(bars, features, params, filters=None, *, normalized_frame, warmup_bars=300, start_bar=None, end_bar=None, target_r=10.0, scan_fn=None, event_gate=None) 返回 ledger 与新 SIGNAL_COLUMNS dataframe。
- normalize_input_frame(raw, *, source_spread_unit, point, tf_ms) 将 points 或 price 正规化一次。二次正规化、重复或倒序时间、无效 OHLC、缺失 spread 均拒绝。
- barframe_from_normalized(frame, *, tick) 从同一规范化 DF 构造原 BarFrame，spread 直接使用价格列。
- build_statefree_filters(params) 直接调用六个确定性工厂，不构造 LLM cache，也不读取 settings。三项 LLM 必须 off。
- ledger_to_signals(ledger, group='filtered') 仅映射 pass stop。显式 group='raw' 可另外获得筛选前 stop 消融组，其中保留重复与 session/veto 候选，绝不能混入 filtered 组。
- execute_common_fixed(frame, signals, config, *, target_r=10.0, close_at_end=False) 为旧候选和 prospective H2 共同执行入口。调用者须提供相同成本、单位、风险及起始可交易 mask。必须固定现金风险，关闭 opposite exit 与 trailing，不传 management_plan。
- run_pilot 显式读取本地历史、版本 JSON 与指定输出目录，只跑候选提取和两次 prefix 检查，不运行绩效比较。

scan_fn、event_gate 和自定义 filters 的注入用于小人工测试。正式提取必须使用真实 scan 与完整六链，空 filters 不能冒充确定性过滤保留。

## 过滤与 ledger

启用链严格保持 DowntrendWideLongFilter → VarianceRatioFilter → PaRangeTradeGate → AtrFloorGate → RegimeSwitch → H1AlignGate。每次调用前后 deepcopy 完整 Signal，保留首个 veto 并短路。过滤后的 stop 再按 meta.max_stop_atr 或原参数上限复检。

每个 raw scan 结果有一行 ledger，包含稳定整型 surrogate、legacy_id、ordinal、entry_type、原始及最终几何、session、event、duplicate、完整 filter_trace、source expiry 和最终提取状态。状态互斥划分为 session、event、duplicate、veto、stopcap、unsupported、invalid_geometry、pass。每行 raw=True，计数总和必须等于 ledger 行数。原 Signal 及嵌套 meta 均不被研究过滤污染。

非 stop 候选的 supported=False。通过其它静态 gate 的 limit、market 或未知类型记 unsupported，不改成 stop。若它先被 session/veto 拒绝，保留先发生的互斥原因并由 supported 字段另外显示其类型限制。

执行后的订单 status 属于另一阶段，应按 signal_id 与 ledger 一对一关联，不覆盖原提取状态。filled 表示订单曾成交，包括当前仍 open 的 position。expired、cancelled、ignored、rejected、期末 pending 属于未成交子类，不能与 nonfilled 汇总重复相加。

## 共同 quote、时钟与单位

- source ts 是 UTC epoch milliseconds，DataFrame index 是同一 bar 的 UTC OPEN。Signal.ts 必须精确等于 OPEN+显式 tf_ms。候选在 bar i 收盘产生，首次成交为 i+1。
- expiry_bar 使用 searchsorted(open_ts, expires_ts, side='left')-1，最后允许 fill 的 OPEN 严格小于源 expiry。该值受输入研究区间截断。prefix 测试比较原始 expires_ts 与候选几何/状态，不声称截断后的 expiry_bar 在不同未来输入长度下不变。
- 主 setup entry 和 stop 原样作为 bid 几何。共同执行统一按新 bid trigger，long fill 再加 spread/slippage，short stop 和 target 由 execute 加一次 spread。旧 buy stop 按 ask 触发，其原成交集合不会被保留。
- fixed10R 的 target 在信号收盘由最终结构 stop 与 entry 计算。旧 tp1/tp_remote 只作 evidence。fill 不平移目标。
- point 只用于 source spread points 到 price 的一次换算。point_value 是每单位每价格变动的现金价值，若 units 定义为 lot，应使用 money_per_price_per_lot，并统一 min/max/step、每单边 commission、slippage 与现金风险。
- 旧 compute_features 不消费 spread。六链读取 spread 的路径由规范化 price BarFrame 提供，当前 v064 ATR spread gate 关闭。不能把 frame_from_df 的 raw spread copy 当作已规范化。
- 共同执行保留 resting_stop gap 风险、stop-first、fill-bar adverse stop 与有利 target 推迟一根的政策。日亏损保护和 max holding 仍可退出。

## 可复现验证

[独立 unittest](<test_common_candidates.py>)直接通过 bundled Python 运行，不加载 pytest 或应用 conftest。脚本显式添加真实 repo、脚本目录与已存在的工作区 _pydeps。可使用 -I 隔离模式。首次环境检查显示 bundled Python 无 pydantic，工作区既有 pydantic 2.10.6 可用，未安装依赖。

测试覆盖 expiry 的严格边界、周末缺口和 -1，重复与倒序时间拒绝、spread 只正规化一次、未知订单类型、重复候选、veto/stopcap/pass 计数守恒、before/after 深拷贝、稳定 ID、小人工 prefix、gap bid 触发与 short spread 单次调整。

本地 pilot 使用 XAUUSD M15 的 2024 前 5000 bars，保留截至窗口末端全部先前历史为旧 features 和周线/H1 filter 预热，只遍历目标 5000 窗口。旧 compute_features 全输入处理一次，两次有候选 cut 再由原始 prefix 重算 features 与全新 filters，比较 ID、geometry、status、原始 source expiry 和完整 filter snapshots。无成交筛选。

最终 pilot 对齐主代理已冻结的共同成本政策，source spread 缺失填 20 points，零值及低于 20 的值也 floor 至 20 points，再统一乘 .01 一次，得到至少 0.20 price。2024 评价窗口缺失数另报，未用全样本中位数估计成本。首轮严格缺失校验失败和曾采用 0.10 缺失补值的候选试跑均留存于 common_candidates_prior_receipts.json，后者不满足共同成本政策，已由 0.20 最终结果取代。该 fallback 只发生在显式 pilot，通用正规化 API 默认严格拒绝缺失值。原 ts_server 留底，旧前日边界和 session offset 保持原特征语义，共同执行日锁仍为 UTC。

输出仅使用 common_candidates_* 前缀，包括完整候选 ledger、可执行 filtered stop signals 和含参数冻结、源代码 hash before/after、prefix 结果与计数的 summary。尚未运行全历史绩效或宣称候选优劣。
