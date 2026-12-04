"""Pydantic settings models for PA Agent."""
from __future__ import annotations
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DecisionStance = Literal["conservative", "balanced", "aggressive", "extreme_aggressive"]
DataSourceKind = Literal[
    "mt5",
    "tradingview",
    "ashare",
    "akshare",
    "eastmoney",
    "eastmoney_futures",
    "tushare",
    "qmt",
]
NormalizationMode = Literal["strict", "lenient"]


class AIProviderSettings(BaseModel):
    """AI provider connection and behaviour settings."""
    model_config = ConfigDict(extra="ignore")

    model: str = "deepseek-flash"
    base_url: str = "https://api.deepseek.com"
    api_key: str = ""
    api_key_encrypted: str = ""
    thinking: bool = True
    reasoning_effort: Literal["low", "medium", "high", "max"] = "low"
    context_window: int = 2_000_000
    #: 备用 provider 链。主通道任何普通异常（非用户取消）都按顺序尝试；
    #: 每个元素是完整的 provider 配置。嵌套的 fallbacks 会被 extra="ignore" 丢弃，
    #: 因此不存在递归。
    fallbacks: list["AIProviderSettings"] = Field(default_factory=list)
    #: 备用链路的 api key（可选）。
    #: 由 glm_backup.ensure_glm_fallback() 自动挂到 fallbacks 链上。
    backup_glm_api_key: str = ""


AIProviderSettings.model_rebuild()


class PromptSettings(BaseModel):
    """Prompt assembly tuning (accuracy-oriented defaults)."""
    model_config = ConfigDict(extra="ignore")

    #: When True, Stage 2 loads every strategy .txt (legacy/test behaviour).
    stage2_load_full_strategy_library: bool = False
    #: When True and the full library is off, Stage 2 gets the formula card
    #: instead of strategy .txt playbooks (H/L, 20GB, barbwire, MM).
    stage2_use_formula_card: bool = True
    experience_max_entries: int = Field(default=0, ge=0, le=10)
    experience_max_chars_per_entry: int = Field(default=400, ge=100, le=4000)
    #: Inject pattern判定表 + 速查 brief into Stage 1 user prompt (reduces missed tags).
    stage1_inject_pattern_briefs: bool = True
    #: When True, Stage 1 uses the short diagnosis card instead of 市场诊断框架.txt.
    stage1_use_diagnosis_card: bool = True
    #: Compact single-line JSON for MarketStateV1 in Stage2 (saves tokens).
    market_state_compact_json: bool = True
    #: Omit duplicate §9.0P cap text in planned-limit block when MarketStateV1 is present.
    stage2_dedupe_caps_with_market_state: bool = True
    #: When True, the system prompt gets a one-line-per-node branch table
    #: instead of the full 二元决策.txt. The file stays on disk for the program.
    use_binary_decision_card: bool = True
    #: Stage1 message layout: full (single turn), continuation (4-msg incremental),
    #: delta (single user: compact prior + new bars + window K table, no chat memory).
    stage1_mode: Literal["full", "continuation", "delta"] = "continuation"
    #: In delta mode, how many newest closed bars to include in OHLC/geometry tables.
    stage1_window_bars: int = Field(default=40, ge=10, le=200)
    #: Delta mode chains each cycle onto the previous conversation. Restart with a fresh
    #: single-turn conversation once the prior chain holds this many messages (0 = only the
    #: token-budget limit applies, i.e. the chain can grow all day).
    stage1_delta_max_chain_messages: int = Field(default=0, ge=0, le=400)


class ValidationSettings(BaseModel):
    """Post-LLM validation behaviour."""
    model_config = ConfigDict(extra="ignore")

    normalization_mode: NormalizationMode = "lenient"
    #: Stage-1 cross-field checks (gate trace, bar_by_bar, pattern tags). Off by default.
    stage1_coherence_checks: bool = False
    #: Stage-2 trace / diagnosis cross-checks (not order safety). Off by default.
    stage2_coherence_checks: bool = False
    trace_semantic_checks: bool = False
    strict_bar_by_bar_features: bool = False
    #: Allow Stage 1 truncated JSON tail repair before failing syntax validation.
    disable_truncation_repair: bool = False
    #: Re-call API with structured feedback when validation fails (format errors).
    retry_enabled: bool = True
    retry_max: int = Field(default=3, ge=0, le=5)
    #: Max retries for category=c semantic errors (subset only).
    retry_max_semantic: int = Field(default=1, ge=0, le=3)
    retry_stage2: bool = True


class GeneralSettings(BaseModel):
    """UI and data-feed general settings."""
    model_config = ConfigDict(extra="ignore")

    analysis_bar_count: int = Field(default=100, ge=2, le=5000)
    refresh_interval_ms: int = 1000
    context_warning_threshold_pct: float = 99_999_999.0
    last_data_source: DataSourceKind = "mt5"
    #: A-share K-line adjust for East Money / Baostock (qfq=前复权)
    kline_adjust: Literal["qfq", "hfq", "none"] = "qfq"
    #: TradingView 交易所；空字符串 =（自动）依次探测预设列表
    last_tradingview_exchange: str = ""
    last_symbol: str = "XAUUSDm"
    last_timeframe: str = "15m"
    #: 允许写入 MT5 / inbox 的分析周期（MVP：仅 15m 下单）
    execution_timeframe: str = "15m"
    #: 上位过滤周期：只产出状态与盖帽，不下单（MVP：1h 只过滤）
    filter_timeframe: str = "1h"
    #: 是否在执行周期分析中注入上位周期过滤状态（实现前仅配置占位）
    htf_filter_enabled: bool = True
    #: 若为 False，filter_timeframe 永不触发 MT5 执行（与 execution_timeframe 分离）
    htf_execute_orders: bool = False
    decision_flow_auto_play: bool = True
    decision_flow_play_seconds: int = 50
    #: 阶段二给出限价/突破/市价单时：警报音、弹窗，并自动切到「决策」页（跳过决策树可视化演示）
    alert_on_order_opportunity: bool = True
    incremental_max_new_bars: int = Field(default=10, ge=0, le=500)
    #: 阶段二交易倾向：balanced=默认；conservative/aggressive 逐级调整下单意愿
    decision_stance: DecisionStance = "balanced"
    #: 决策树可视化：在「整图适配」基础上的缩放百分比（100=与适配一致；可任意放大，仅下限 10%）
    decision_flow_default_zoom_pct: int = Field(default=600, ge=10)
    #: 「实时」页思考过程/撰写回答框与追问输入框的等宽字体字号（pt）
    stream_pane_font_pt: int = Field(default=11, ge=8, le=28)
    #: K 线图上 #序号 标签的字号（pt）
    chart_seq_label_font_pt: int = Field(default=11, ge=6, le=24)
    #: 两阶段分析结束后是否自动恢复 K 线图表实时刷新
    auto_resume_chart_after_analysis: bool = False
    #: 持续跟踪分析：有新K线收盘时自动触发新一轮分析
    keep_analysis: bool = False
    #: 重试后取消持续跟踪分析：校验失败触发重试后自动关闭 keep_analysis
    cancel_keep_analysis_on_retry: bool = False
    #: 交易决策置信度门槛：仅当 trade_confidence >= 此值时，才视为有下单机会（弹窗警报并提供决策详情）
    #: 0 = 关闭该门槛（默认），任何通过其它检查的方案都按原样展示
    decision_confidence_threshold: int = Field(default=0, ge=0, le=100)
    #: 开启下根K线预期功能；关闭时不向模型请求该预测，节省 token
    enable_next_bar_prediction: bool = False
    #: 开启下一市场周期预测；关闭时不向模型请求该旁注，节省 token
    enable_next_cycle_prediction: bool = False
    #: 同一结构位 entry 相差≤3跳时，禁止反向新方案的冷却 K 线根数（已收盘）
    structure_flip_cooldown_bars: int = Field(default=3, ge=1, le=50)
    #: 每轮额外跑影子 Stage2（照常落库、纸面模拟）；是否下 MT5 仅由 mt5_live_lanes 决定
    shadow_scenarios_enabled: bool = Field(default=True)
    shadow_scenario_lanes: list[str] = Field(
        default_factory=lambda: ["no_htf", "no_cap"],
        description="Lane ids: no_htf, no_cap (max 3)",
    )
    shadow_sim_forward_bars: int = Field(default=40, ge=5, le=200)
    #: 当前实盘策略：哪些 lane 写 inbox 并执行 MT5（production / no_htf / no_cap）；null=旧开关兼容
    mt5_live_lanes: list[str] | None = Field(default=None)
    #: 正式 lane 是否下 MT5（仅当 mt5_live_lanes 为 null 时生效）
    main_lane_mt5_execute: bool = Field(default=True)
    #: 影子 lane 是否下 MT5（仅当 mt5_live_lanes 为 null 时生效）
    shadow_mt5_execute: bool = Field(default=True)
    shadow_magic_offset_no_htf: int = Field(default=1, ge=0, le=99)
    shadow_magic_offset_no_cap: int = Field(default=2, ge=0, le=99)
    #: 严入口（高潮/转换期少挂浅支撑限价 + 略抬止损下限）的作用范围。
    #: off=关闭；dry_run_only=仅 mt5_execution.dry_run=true；
    #: nonlive_shadow_or_dry_run=dry_run，或未进入 mt5_live_lanes 的纸面影子车道。
    #: 默认不作用于正式实盘，也不作用于正在 MT5 下单的影子车道（如 no_htf/no_cap）。
    strict_entry_rules_mode: Literal["off", "dry_run_only", "nonlive_shadow_or_dry_run"] = (
        "nonlive_shadow_or_dry_run"
    )
    #: 纸面观察车道 id（须写入 shadow_scenario_lanes，但不要写入 mt5_live_lanes）
    strict_entry_shadow_lane: str = Field(default="confirm_retest")
    strict_block_planned_limit_in_climax: bool = Field(
        default=True,
        description="When strict entry applies: block unconfirmed §9.0P limits in climax/transition",
    )

    @field_validator("mt5_live_lanes", mode="before")
    @classmethod
    def _coerce_mt5_live_lanes(cls, v: object) -> object:
        if v is None:
            return None
        if not isinstance(v, list):
            return v
        valid = frozenset({"production", "no_htf", "no_cap"})
        out: list[str] = []
        for item in v:
            sid = str(item).strip()
            if sid in valid and sid not in out:
                out.append(sid)
        return out

    @field_validator("last_data_source", mode="before")
    @classmethod
    def _coerce_legacy_data_source(cls, v: object) -> object:
        if v in ("yfinance", "eastmoney", "adata", "a_share"):
            return "ashare"
        if v == "tushare":
            return "tushare"
        if v == "qmt":
            return "qmt"
        return v

    @field_validator("decision_flow_default_zoom_pct", mode="before")
    @classmethod
    def _coerce_zoom_pct(cls, v: object) -> object:
        if v is None:
            return 50
        return v


_FEISHU_CONFIG_KEYS = (
    "enabled",
    "webhook_url",
    "secret",
    "app_id",
    "app_secret",
    "notify_on_order_only",
)


class FeishuSettings(BaseModel):
    """Feishu bot notification settings (persisted in settings.json)."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    webhook_url: str = ""
    secret: str = ""
    app_id: str = ""
    app_secret: str = ""
    #: True = only push when there is an order opportunity.
    notify_on_order_only: bool = True


class TushareSettings(BaseModel):
    """Tushare Pro data source settings (persisted in ignored settings.json)."""
    model_config = ConfigDict(extra="ignore")

    token: str = ""


class PushPlusSettings(BaseModel):
    """PushPlus notification settings (settings.json only; no GUI)."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    token: str = ""
    #: 为 true 时仅推送有下单机会；不下单/观望不推
    notify_on_order_only: bool = Field(default=True)


class QmtRpcSettings(BaseModel):
    """Big QMT / xtquant-big-convert RPC client (must match QMT-side bridge)."""
    model_config = ConfigDict(extra="ignore")

    account_id: str = ""
    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=5, ge=0, le=15)
    redis_username: str = ""
    redis_password: str = ""
    transport: Literal["redis", "zmq"] = "zmq"
    zmq_host: str = "127.0.0.1"
    zmq_port: int | None = None
    rpc_timeout_seconds: float = Field(default=30.0, ge=5.0, le=300.0)


class TrailProfitTier(BaseModel):
    """Leg B trail: at ``min_profit_r`` (R multiples) use this ATR multiplier (wider = looser)."""

    model_config = ConfigDict(extra="ignore")

    min_profit_r: float = Field(default=0.0, ge=0.0, le=50.0)
    atr_multiplier: float = Field(default=2.5, gt=0.1, le=20.0)


class Mt5ExecutionSettings(BaseModel):
    """PA → MT5 bridge (MetaTrader5 Python API). Primary: XAUUSD @ 15m decisions."""

    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    dry_run: bool = True
    symbol: str = "XAUUSD"
    terminal_path: str = Field(
        default=r"C:\Program Files\TMGM MT5 Terminal\terminal64.exe",
    )
    magic_number: int = 20260410
    risk_percent_per_trade: float = Field(default=1.0, gt=0.0, le=10.0)
    fixed_lots: float = Field(
        default=0.0,
        ge=0.0,
        description="If > 0, ignore risk_percent and use fixed volume",
    )
    max_slippage_points: int = Field(default=30, ge=0, le=500)
    min_margin_level: float = Field(
        default=200.0,
        ge=0.0,
        description="Block new entries when margin level % is below this (0=off)",
    )
    max_positions_per_symbol: int = Field(
        default=2,
        ge=1,
        le=10,
        description="tp1_trail mode opens two legs (A+B); use at least 2",
    )
    close_opposite_before_entry: bool = True
    cancel_pending_before_new_entry: bool = Field(
        default=True,
        description="Remove existing PA pending orders on symbol before placing a new plan",
    )
    allow_new_entry_only_when_flat: bool = Field(
        default=True,
        description="Block new entries while any PA position is open on the symbol",
    )
    cancel_pending_when_no_order: bool = Field(
        default=True,
        description=(
            "When Stage2 is 不下单, honor decision.pa_pending_action: "
            "cancel only if model sets cancel; default keep existing PA pending"
        ),
    )
    skip_analysis_when_exposure: bool = Field(
        default=True,
        description=(
            "Headless loop: skip Stage1/2 while PA has an open **position** "
            "(serve handles trail). Resting limits/plan files still run analysis."
        ),
    )
    auto_execute_after_stage2: bool = False
    auto_start_serve_with_pa: bool = Field(
        default=True,
        description="When PA GUI starts, spawn pa_mt5_bridge serve (inbox + trail)",
    )
    serve_inbox_interval: float = Field(default=2.0, ge=0.5, le=60.0)
    serve_positions_interval: float = Field(
        default=0.0,
        ge=0.0,
        le=600.0,
        description=(
            "Min seconds between open-plan / TP1 / trail runs inside serve. "
            "0 = every inbox tick on the same MT5 session (no extra connect)."
        ),
    )
    execute_inbox_immediately: bool = Field(
        default=True,
        description=(
            "After Stage2 writes inbox JSON, run gate+execute in-process immediately "
            "(serve still handles trail); reduces extra poll delay"
        ),
    )
    entry_legs_mode: Literal["single", "tp1_trail", "single_tp1_trail"] = Field(
        default="single_tp1_trail",
        description=(
            "single_tp1_trail: one order, partial at TP1, trail remainder; "
            "tp1_trail: two orders A/B; single: one order fixed TP1"
        ),
    )
    leg_a_volume_ratio: float = Field(
        default=0.5,
        gt=0.0,
        lt=1.0,
        description="tp1_trail: leg A fraction; single_tp1_trail: volume to close at TP1",
    )
    tp1_partial_close_ratio: float = Field(
        default=0.0,
        ge=0.0,
        lt=1.0,
        description="If >0, overrides leg_a_volume_ratio for single_tp1_trail partial at TP1",
    )
    trail_atr_period: int = Field(default=14, ge=2, le=100)
    trail_atr_multiplier: float = Field(
        default=2.5,
        gt=0.1,
        le=20.0,
        description="Fallback ATR mult when profit tiers disabled or empty",
    )
    trail_profit_tiers_enabled: bool = Field(
        default=True,
        description="Loosen trail (higher ATR mult) as floating profit R increases",
    )
    trail_profit_tiers: list[TrailProfitTier] = Field(
        default_factory=lambda: [
            TrailProfitTier(min_profit_r=0.0, atr_multiplier=1.8),
            TrailProfitTier(min_profit_r=1.0, atr_multiplier=2.5),
            TrailProfitTier(min_profit_r=2.0, atr_multiplier=3.5),
            TrailProfitTier(min_profit_r=3.0, atr_multiplier=5.0),
        ],
    )
    trail_swing_bars: int = Field(
        default=5,
        ge=2,
        le=50,
        description="Lookback on closed 15m bars for swing extreme in trail SL",
    )
    trail_breakeven_after_tp1: bool = Field(
        default=True,
        description="When leg A is closed (TP1), move leg B stop to entry+buffer",
    )
    trail_breakeven_buffer_price: float = Field(
        default=0.0,
        ge=0.0,
        description="Added to entry for BE stop on B (0 = entry only)",
    )
    pre_tp1_protect_enabled: bool = Field(
        default=True,
        description=(
            "Before TP1 on single_tp1_trail: lock profit when near target or trail after min R"
        ),
    )
    pre_tp1_progress_fraction: float = Field(
        default=0.80,
        ge=0.0,
        le=1.0,
        description="MFE progress entry→TP1 that counts as near TP1",
    )
    pre_tp1_near_atr: float = Field(
        default=0.25,
        ge=0.0,
        le=5.0,
        description="Also near TP1 when MFE within this many ATR of tp1",
    )
    pre_tp1_lock_profit_r: float = Field(
        default=0.3,
        ge=0.0,
        le=10.0,
        description="When near TP1, tighten SL to lock this many R",
    )
    pre_tp1_trail_min_profit_r: float = Field(
        default=1.0,
        ge=0.0,
        le=20.0,
        description="Before TP1, allow 15m swing trail once floating profit reaches this R",
    )
    post_tp1_trail_enabled: bool = Field(
        default=True,
        description="After TP1 partial: tighter swing+MFE trail (not profit-tier ATR)",
    )
    post_tp1_swing_bars: int = Field(
        default=3,
        ge=2,
        le=20,
        description="Closed 15m bars for post-TP1 swing extreme",
    )
    post_tp1_swing_atr_mult: float = Field(
        default=1.6,
        ge=0.1,
        le=10.0,
        description="ATR multiplier on post-TP1 swing trail",
    )
    post_tp1_mfe_atr_mult: float = Field(
        default=1.5,
        ge=0.1,
        le=10.0,
        description="ATR multiplier on MFE chandelier after TP1 partial",
    )
    post_tp1_min_lock_profit_r: float = Field(
        default=0.3,
        ge=0.0,
        le=10.0,
        description="Post-TP1 trail floor: never set SL looser than this locked R",
    )
    post_tp1_lock_profit_r: float = Field(
        default=0.5,
        ge=0.0,
        le=10.0,
        description=(
            "At TP1 partial fill: tighten SL to this R (+ breakeven buffer); "
            "floor uses max(this, post_tp1_min_lock_profit_r)"
        ),
    )
    leg_b_use_tp2_cap: bool = Field(
        default=False,
        description="If true, set broker TP on leg B to decision take_profit_price_2",
    )
    execution_gate_enabled: bool = Field(
        default=True,
        description="Rule gate at execute time (MT5 tick + closed 15m K1)",
    )
    gate_crossed_limit_action: Literal["skip", "market"] = Field(
        default="skip",
        description="When limit entry already crossed: skip order or convert to market",
    )
    gate_max_entry_deviation_atr: float = Field(
        default=2.0,
        ge=0.0,
        le=20.0,
        description="Max |market-entry| in ATR units for limits (0=off)",
    )
    gate_atr_period: int = Field(default=14, ge=2, le=100)
    gate_check_k1_stop: bool = Field(
        default=True,
        description=(
            "Reject when stop is invalidated on K1. For resting limits "
            "(buy below ask / sell above bid), only live bid/ask through stop counts"
        ),
    )
    gate_check_rr: bool = True
    gate_check_trader_equation: bool = True
    gate_check_min_stop_risk: bool = Field(
        default=True,
        description="Reject when |entry-stop| is below ATR/median-range floor",
    )
    risk_guard_enabled: bool = Field(
        default=True,
        description="Account-level guard before every new entry (total open risk, daily loss)",
    )
    max_total_risk_percent: float = Field(
        default=3.0,
        ge=0.0,
        le=100.0,
        description=(
            "Reject a new entry when (initial risk of every other PA position/pending, "
            "all lanes) + this entry's risk exceeds this % of equity (0=off). "
            "Risk of a position whose stop already sits at/past entry counts as 0."
        ),
    )
    max_daily_loss_percent: float = Field(
        default=6.0,
        ge=0.0,
        le=100.0,
        description=(
            "Reject new entries for the rest of the broker day once realized PnL of all PA "
            "magics (profit+commission+swap) is below -X% of equity (0=off)"
        ),
    )
    max_consecutive_losses: int = Field(
        default=0,
        ge=0,
        le=50,
        description="Reject new entries after N consecutive losing closes today (0=off)",
    )
    max_risk_overshoot_ratio: float = Field(
        default=0.0,
        ge=0.0,
        le=20.0,
        description=(
            "Sizing rounds UP to the broker minimum lot, so a wide stop can risk far more than "
            "risk_percent_per_trade. Reject the entry when actual risk exceeds target x this "
            "ratio (e.g. 1.5). 0 = off (legacy). Ignored when fixed_lots > 0."
        ),
    )
    pending_expire_bars: int = Field(
        default=0,
        ge=0,
        le=200,
        description=(
            "Resting limit/stop orders expire after N x 15m bars (0 = GTC, legacy). "
            "Uses ORDER_TIME_SPECIFIED."
        ),
    )
    audit_db_enabled: bool = Field(
        default=True,
        description="Mirror execution audit to local PostgreSQL (see audit_postgres_dsn)",
    )
    audit_postgres_dsn: str = Field(
        default="postgresql://postgres:postgres@127.0.0.1:5432/pa_agent",
        description=(
            "PA audit DB DSN (pa_execution_events / pa_plan_snapshots / pa_ops_log). "
            "Override with env PA_AUDIT_POSTGRES_DSN"
        ),
    )


class RiskSettings(BaseModel):
    """盈亏比（risk/reward）风控配置.

    改造前 RR 是三层硬编码（代码常量 + 提示词文本 + 配置缺失），且代码与
    提示词**互相独立**，改一处会导致模型看到的标准与程序校验的标准脱节。
    本模型把它们合并为单一来源：``min_rr`` / ``max_tp1_rr`` 同时驱动
    ``trade_metrics`` 的校验与 ``prompt_assembler`` 的提示词渲染。

    语义说明：
      * ``min_rr``    —— 下单所需的最低「回报÷风险」；低于此值判 «10.3=否»
      * ``max_tp1_rr`` —— TP1 盈亏比上限，兼作**修正目标**：模型给出更高
        RR 时，程序向外扩 stop 直到 RR ≤ 此值（保持 TP1/TP2 不变）。

    默认 (1.2, None) 解析为合规区间 [1.2, 1.2]（锁死 1.2 盈亏比）。
    ``max_tp1_rr`` 留空（None）时**自动跟随 ``min_rr``**，这样用户只调下限
    也能得到自洽的区间，不必同时填两项。可在 GUI「其他通用设置」中修改。
    """
    model_config = ConfigDict(extra="ignore")

    min_rr: float = Field(default=1.2, gt=0.0, le=10.0)
    max_tp1_rr: float | None = Field(default=None, gt=0.0, le=10.0)
    min_stop_risk_atr: float = Field(
        default=0.35,
        ge=0.0,
        le=5.0,
        description="Min |entry-stop| in ATR14 units on K1 (0=off)",
    )
    min_stop_median_range_ratio: float = Field(
        default=0.6,
        ge=0.0,
        le=3.0,
        description="Min |entry-stop| vs median 15m bar range lookback (0=off)",
    )
    #: Used only when general.strict_entry_rules_mode applies (shadow paper / dry_run).
    #: Production continues to use min_stop_risk_atr / min_stop_median_range_ratio.
    strict_min_stop_risk_atr: float = Field(
        default=0.50,
        ge=0.0,
        le=5.0,
        description="Shadow/dry-run min |entry-stop| in ATR14 units (0=off)",
    )
    strict_min_stop_median_range_ratio: float = Field(
        default=0.70,
        ge=0.0,
        le=3.0,
        description="Shadow/dry-run min |entry-stop| vs median 15m range (0=off)",
    )

    @property
    def effective_max_tp1_rr(self) -> float:
        """上限的生效值：未显式设置时跟随下限。"""
        return self.min_rr if self.max_tp1_rr is None else self.max_tp1_rr

    @model_validator(mode="after")
    def _check_bounds(self) -> "RiskSettings":
        """显式设置的上限必须 ≥ 下限，否则合规区间为空、任何方案都无法通过。"""
        if self.max_tp1_rr is not None and self.max_tp1_rr < self.min_rr:
            raise ValueError(
                f"max_tp1_rr ({self.max_tp1_rr}) 不得小于 min_rr ({self.min_rr})；"
                "否则不存在任何合规的盈亏比"
            )
        return self


class MarketDataSettings(BaseModel):
    """SQLite bar store + analysis run index (token/replay)."""
    model_config = ConfigDict(extra="ignore")

    enabled: bool = True
    sqlite_path: str = Field(
        default="",
        description="Empty = logs/market_data.sqlite under project root",
    )
    feature_rev: int = Field(default=1, ge=1, le=99)
    persist_on_analysis: bool = True


class Settings(BaseModel):
    """Root settings object persisted to config/settings.json."""
    model_config = ConfigDict(extra="ignore")

    provider: AIProviderSettings = Field(default_factory=AIProviderSettings)
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    prompt: PromptSettings = Field(default_factory=PromptSettings)
    market_data: MarketDataSettings = Field(default_factory=MarketDataSettings)
    validation: ValidationSettings = Field(default_factory=ValidationSettings)
    feishu: FeishuSettings = Field(default_factory=FeishuSettings)
    pushplus: PushPlusSettings = Field(default_factory=PushPlusSettings)
    tushare: TushareSettings = Field(default_factory=TushareSettings)
    qmt: QmtRpcSettings = Field(default_factory=QmtRpcSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    mt5_execution: Mt5ExecutionSettings = Field(default_factory=Mt5ExecutionSettings)


def provider_api_key_configured(settings: Settings | None) -> bool:
    """Return True when a non-empty API key is loaded in memory."""
    if settings is None:
        return False
    return bool((settings.provider.api_key or "").strip())


# ── Persistence ───────────────────────────────────────────────────────────────
import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)


def _migrate_legacy_feishu_json(raw: dict, settings_path: Path) -> bool:
    """Merge legacy config/feishu.json into settings.feishu when needed."""
    legacy_path = settings_path.parent / "feishu.json"
    if not legacy_path.exists():
        return False

    feishu = raw.setdefault("feishu", {})
    if (feishu.get("webhook_url") or "").strip():
        return False

    try:
        legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("legacy feishu.json unreadable (%s); skipping migration", exc)
        return False

    migrated = False
    for key in _FEISHU_CONFIG_KEYS:
        if key not in legacy:
            continue
        value = legacy.get(key)
        if value in (None, ""):
            continue
        if feishu.get(key) in (None, ""):
            feishu[key] = value
            migrated = True
    if migrated:
        logger.info("Migrated Feishu config from %s into settings.json", legacy_path)
    return migrated


def load_settings(path: Path | None = None) -> "Settings":
    """Load settings from *path* (default: SETTINGS_JSON_PATH).

    Returns default Settings and writes them to disk if the file is absent.
    """
    from pa_agent.config.paths import SETTINGS_JSON_PATH

    path = path or SETTINGS_JSON_PATH

    if not path.exists():
        defaults = Settings()
        save_settings(defaults, path)
        return defaults

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("settings.json unreadable (%s); using defaults", exc)
        return Settings()

    # Migrate legacy field names
    general = raw.get("general", {})
    if "cost_warning_threshold_pct" in general and "context_warning_threshold_pct" not in general:
        general["context_warning_threshold_pct"] = general.pop("cost_warning_threshold_pct")
    general.pop("last_htf_text", None)
    from pa_agent.data.market_defaults import migrate_general_gold_defaults

    migrate_general_gold_defaults(general)
    if "default_bar_count" in general and "analysis_bar_count" not in general:
        general["analysis_bar_count"] = general.pop("default_bar_count")
    raw["general"] = general
    provider = raw.get("provider", {})
    provider.pop("pricing", None)
    raw["provider"] = provider

    # Migrate legacy encrypted key: drop it, api_key already in provider dict
    raw.setdefault("provider", {}).setdefault("api_key", "")

    migrated_feishu = _migrate_legacy_feishu_json(raw, path)
    settings = Settings.model_validate(raw)
    dirty = migrated_feishu
    if settings.pushplus.enabled and not settings.pushplus.token.strip():
        if not (os.environ.get("PUSHPLUS_TOKEN") or "").strip():
            settings.pushplus.enabled = False
            logger.info(
                "PushPlus enabled but token empty — auto-disabled "
                "(Feishu notifications unaffected)"
            )
            dirty = True
    if dirty:
        save_settings(settings, path)
    return settings


def save_settings(settings: "Settings", path: Path | None = None) -> None:
    """Persist settings to *path* (default: SETTINGS_JSON_PATH)."""
    from pa_agent.config.paths import SETTINGS_JSON_PATH

    path = path or SETTINGS_JSON_PATH
    path.parent.mkdir(parents=True, exist_ok=True)

    data = settings.model_dump()

    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
