"""All feature rows use only this closed bar and its predecessors."""
import numpy as np
import pandas as pd
from .config import FeatureConfig

def build_features(frame: pd.DataFrame, config: FeatureConfig) -> pd.DataFrame:
    if not isinstance(frame, pd.DataFrame) or not isinstance(frame.index, pd.DatetimeIndex):
        raise ValueError('frame must have a DatetimeIndex')
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing or frame.index.hasnans:
        raise ValueError('index must be unique, increasing and non-null')
    required = ['open','high','low','close']
    if any(c not in frame.columns for c in required) or not frame.columns.is_unique:
        raise ValueError('unique lowercase OHLC columns required')
    f = frame[required + (['spread'] if 'spread' in frame else [])].astype(float).copy()
    if not np.isfinite(f.to_numpy()).all():
        raise ValueError('OHLC/spread values must be finite')
    if ((f.high < f[['open','close','low']].max(axis=1)) | (f.low > f[['open','close','high']].min(axis=1))).any():
        raise ValueError('invalid OHLC geometry')
    if 'spread' in f and (f.spread < 0).any():
        raise ValueError('spread must be nonnegative in price units')
    previous_close = f.close.shift(1)
    tr = pd.concat([f.high-f.low, (f.high-previous_close).abs(), (f.low-previous_close).abs()],axis=1).max(axis=1)
    f['atr'] = tr.ewm(alpha=1/config.atr_period,adjust=False,min_periods=config.atr_period).mean()
    f['ema'] = f.close.ewm(span=config.ema_period,adjust=False,min_periods=config.ema_period).mean()
    f['ema_slope'] = f.ema.diff()/f.atr
    width = (f.high-f.low).replace(0,np.nan)
    f['body'] = (f.close-f.open).abs()/width
    f['close_position'] = (f.close-f.low)/width
    f['bar_direction'] = np.sign(f.close-f.open)
    intersection = (np.minimum(f.high,f.high.shift(1))-np.maximum(f.low,f.low.shift(1))).clip(lower=0)
    union = (np.maximum(f.high,f.high.shift(1))-np.minimum(f.low,f.low.shift(1))).replace(0,np.nan)
    f['overlap'] = intersection/union
    f['overlap_mean'] = f.overlap.rolling(config.overlap_period,min_periods=config.overlap_period).mean()
    travel = f.close.diff().abs().rolling(config.efficiency_period).sum()
    f['efficiency'] = (f.close-f.close.shift(config.efficiency_period)).abs()/travel.replace(0,np.nan)
    f['previous_high'] = f.high.shift(1).rolling(config.range_lookback).max()
    f['previous_low'] = f.low.shift(1).rolling(config.range_lookback).min()
    f['ready'] = f[['atr','ema','ema_slope','body','close_position','overlap_mean','efficiency','previous_high','previous_low']].notna().all(axis=1) & (f.atr > 0)
    return f
