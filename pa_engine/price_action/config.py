"""Validated, immutable parameters for the standalone price-action engine."""
from dataclasses import dataclass, field, fields
from math import isfinite

@dataclass(frozen=True)
class FeatureConfig:
    atr_period: int = 14
    ema_period: int = 20
    range_lookback: int = 20
    efficiency_period: int = 10
    overlap_period: int = 5
    def __post_init__(self):
        for f in fields(self):
            if type(getattr(self, f.name)) is not int or getattr(self, f.name) < 2:
                raise ValueError(f'{f.name} must be an integer >= 2')

@dataclass(frozen=True)
class StrategyConfig:
    enabled_setups: tuple = ('breakout_pullback', 'second_entry', 'range_rejection')
    strong_body: float = 0.60
    strong_close: float = 0.75
    breakout_atr: float = 0.10
    follow_body: float = 0.40
    narrow_efficiency: float = 0.55
    broad_efficiency: float = 0.25
    range_overlap: float = 0.55
    narrow_overlap: float = 0.45
    ema_slope_atr: float = 0.05
    state_confirm_bars: int = 2
    breakout_memory_bars: int = 12
    setup_expiry_bars: int = 12
    order_lifetime_bars: int = 3
    level_tolerance_atr: float = 0.35
    stop_buffer_atr: float = 0.10
    entry_buffer_atr: float = 0.02
    min_risk_atr: float = 0.10
    max_risk_atr: float = 4.0
    range_edge_fraction: float = 0.20
    range_target: str = 'midpoint'
    trend_target_r: float = 2.0
    channel_target_r: float = 1.5
    measured_move_fraction: float = 1.0
    second_entry_leg_atr: float = 0.25
    second_entry_invalidation_atr: float = 0.50
    min_reward_risk: float = 0.50
    def __post_init__(self):
        allowed = {'breakout_pullback', 'second_entry', 'range_rejection'}
        if not isinstance(self.enabled_setups, tuple) or len(set(self.enabled_setups)) != len(self.enabled_setups) or not set(self.enabled_setups) <= allowed:
            raise ValueError('enabled_setups must be a unique tuple of supported names')
        if self.range_target not in ('midpoint', 'opposite'):
            raise ValueError('range_target must be midpoint or opposite')
        for f in fields(self):
            v = getattr(self, f.name)
            if f.name in ('enabled_setups','range_target'):
                continue
            if not isinstance(v,(int,float)) or isinstance(v,bool) or not isfinite(v) or v<=0:
                raise ValueError(f'{f.name} must be numeric, finite and positive')
        for name in ('state_confirm_bars', 'breakout_memory_bars', 'setup_expiry_bars', 'order_lifetime_bars'):
            if type(getattr(self, name)) is not int:
                raise ValueError(f'{name} must be an integer')
        for name in ('strong_body','strong_close','follow_body','narrow_efficiency','broad_efficiency','range_overlap','narrow_overlap','range_edge_fraction'):
            if getattr(self, name) >= 1:
                raise ValueError(f'{name} must be < 1')
        if self.strong_close <= .5 or self.range_edge_fraction >= .5 or self.broad_efficiency >= self.narrow_efficiency or self.min_risk_atr >= self.max_risk_atr:
            raise ValueError('inconsistent strategy thresholds')

@dataclass(frozen=True)
class ExecutionConfig:
    initial_equity: float = 10000.0
    risk_fraction: float = 0.01
    risk_cash: float | None = None
    point_value: float = 1.0
    spread: float = 0.0
    slippage: float = 0.0
    commission_per_unit: float = 0.0
    max_units: float = 1000000000.0
    min_units: float = 0.00000001
    unit_step: float = 0.00000001
    max_holding_bars: int = 40
    daily_loss_fraction: float = 0.03
    exit_on_opposite_strong: bool = False
    trail_structure: bool = False
    fill_risk_policy: str = 'resting_stop'
    def __post_init__(self):
        for f in fields(self):
            v = getattr(self, f.name)
            if f.name in ('exit_on_opposite_strong','trail_structure','fill_risk_policy'):
                continue
            if v is None and f.name=='risk_cash':
                continue
            if isinstance(v,bool):
                raise ValueError(f'{f.name} must be numeric, not bool')
            if not isinstance(v, (int, float)) or not isfinite(v) or v < 0:
                raise ValueError(f'{f.name} must be finite and nonnegative')
        for name in ('initial_equity','risk_fraction','point_value','max_units','min_units','unit_step','max_holding_bars','daily_loss_fraction'):
            if getattr(self, name) <= 0:
                raise ValueError(f'{name} must be positive')
        if self.risk_cash is not None and self.risk_cash <= 0:
            raise ValueError('risk_cash must be positive or None')
        if self.risk_fraction > 1 or self.daily_loss_fraction > 1 or self.min_units > self.max_units:
            raise ValueError('invalid risk or size bounds')
        if type(self.max_holding_bars) is not int:
            raise ValueError('max_holding_bars must be an integer')
        if self.fill_risk_policy not in ('resting_stop','research_strict'):
            raise ValueError('fill_risk_policy must be resting_stop or research_strict')
        if type(self.exit_on_opposite_strong) is not bool or type(self.trail_structure) is not bool:
            raise ValueError('exit/trail switches must be bool')

@dataclass(frozen=True)
class PAConfig:
    features: FeatureConfig = field(default_factory=FeatureConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    def __post_init__(self):
        for name, kind in (('features',FeatureConfig),('strategy',StrategyConfig),('execution',ExecutionConfig)):
            if not isinstance(getattr(self,name),kind):
                raise ValueError(f'{name} must be {kind.__name__}')
