"""Independent causal price action research engine. No LLM or legacy imports."""
from .config import PAConfig, FeatureConfig, StrategyConfig, ExecutionConfig
from .types import PAResult
from .features import build_features
from .strategy import generate
from .execution import execute

__all__ = ['run','PAConfig','FeatureConfig','StrategyConfig','ExecutionConfig','PAResult','build_features']

def run(frame, config=None, *, close_at_end=False):
    """Evaluate bid OHLC bars, preserving open positions by default.

    Optional spread column is in price units and overrides fixed config spread.
    Signal rows are immutable decisions plus execution lifecycle annotations.
    """
    config=PAConfig() if config is None else config
    if not isinstance(config,PAConfig) or type(close_at_end) is not bool:
        raise ValueError('config must be PAConfig and close_at_end must be bool')
    features=build_features(frame,config.features)
    signals,states,journal=generate(features,config.strategy)
    trades,signals,summary=execute(features,signals,config,close_at_end)
    return PAResult(trades=trades,signals=signals,states=states,features=features,summary=summary,journal=journal)
