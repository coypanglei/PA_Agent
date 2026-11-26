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
    experience_max_entries: int = Field(default=0, ge=0, le=10)
    experience_max_chars_per_entry: int = Field(default=400, ge=100, le=4000)
    #: Inject pattern判定表 + 速查 brief into Stage 1 user prompt (reduces missed tags).
    stage1_inject_pattern_briefs: bool = True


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
    #: 同一结构位 entry 相差≤3跳时，禁止反向新方案的冷却 K 线根数（已收盘）
    structure_flip_cooldown_bars: int = Field(default=3, ge=1, le=50)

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
    auto_execute_after_stage2: bool = False
    auto_start_serve_with_pa: bool = Field(
        default=True,
        description="When PA GUI starts, spawn pa_mt5_bridge serve (inbox + trail)",
    )
    serve_inbox_interval: float = Field(default=2.0, ge=0.5, le=60.0)
    serve_positions_interval: float = Field(default=30.0, ge=1.0, le=600.0)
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


class Settings(BaseModel):
    """Root settings object persisted to config/settings.json."""
    model_config = ConfigDict(extra="ignore")

    provider: AIProviderSettings = Field(default_factory=AIProviderSettings)
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    prompt: PromptSettings = Field(default_factory=PromptSettings)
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
