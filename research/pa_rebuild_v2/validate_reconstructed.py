"""Frozen retrospective offline XAUUSD reconstruction ablations.

No settings, network, installation, live engine or legacy execution imports.
"""
from dataclasses import asdict, replace
from pathlib import Path
import argparse
import hashlib
import json
import sys
import time
import gc
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent / '_pydeps')]
import numpy as np
import pandas as pd
from pa_engine.price_action.reconstructed import (ReconstructedConfig,
    prepare_reconstructed, execute_reconstructed)
from pa_engine.price_action.config import PAConfig
from pa_engine.price_action.video_entries import VideoEntryConfig

OUT = Path(__file__).resolve().parent
PRODUCTION = ['pa_engine/__init__.py'] + ['pa_engine/price_action/' + name for name in
    ('__init__.py', 'config.py', 'types.py', 'features.py', 'strategy.py', 'execution.py',
     'structural.py', 'context.py', 'video_entries.py', 'managed_execution.py', 'reconstructed.py')]
SOURCES = PRODUCTION + ['research/pa_rebuild_v2/validate_reconstructed.py',
                          'research/pa_rebuild_v2/test_reconstructed.py']
SPLITS = {'train': ('2009-01-01','2021-01-01'),
          'validation': ('2021-01-01','2024-01-01'), 'test': ('2024-01-01','2027-01-01')}


def hashes():
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES}


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding='utf-8')


def load():
    path = ROOT / 'data/history/XAUUSD_M15.parquet'
    spec_path = ROOT / 'data/history/XAUUSD_spec.json'
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    raw = pd.read_parquet(path)
    if raw.ts.isna().any() or raw.ts.duplicated().any() or not raw.ts.is_monotonic_increasing:
        raise ValueError('ts must be unique increasing non-null UTC milliseconds')
    frame = raw[['open','high','low','close']].copy()
    frame.index = pd.to_datetime(raw.ts, unit='ms', utc=True)
    frame['spread'] = raw.spread.fillna(0).to_numpy() * spec['point']
    train = frame.loc[frame.index < pd.Timestamp('2021-01-01', tz='UTC')]
    if train.empty:
        raise ValueError('training data required to freeze slippage')
    previous = train.close.shift()
    tr = pd.concat([train.high-train.low, (train.high-previous).abs(),
                    (train.low-previous).abs()], axis=1).max(axis=1)
    slip = float(tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean().median()*.02)
    audit = dict(rows=len(raw), start=str(frame.index.min()), end=str(frame.index.max()),
        missing_spread=int(raw.spread.isna().sum()), zero_spread=int(raw.spread.eq(0).sum()),
        data_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        spec_sha256=hashlib.sha256(spec_path.read_bytes()).hexdigest(),
        spread_units='raw points multiplied by point', ts_units='UTC milliseconds',
        point=spec['point'], tick_size=spec['tick_size'], slippage_train_atr_median_2pct=slip)
    return frame, spec, slip, audit


def statistics(trades, start, end, repetitions=3000):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if start.tzinfo is None: start = start.tz_localize('UTC')
    if end.tzinfo is None: end = end.tz_localize('UTC')
    times = pd.to_datetime(trades.exit_time, utc=True)
    t = trades.loc[(times >= start) & (times < end)]
    r = t.r_multiple.astype(float)
    first = start.normalize() - pd.Timedelta(days=start.weekday())
    weeks = pd.date_range(first, end-pd.Timedelta(nanoseconds=1), freq='7D')
    weekly = pd.Series(0., index=weeks)
    if len(t):
        tt = pd.to_datetime(t.exit_time, utc=True)
        ww = tt.dt.normalize() - pd.to_timedelta(tt.dt.weekday, unit='D')
        sums = pd.Series(r.to_numpy(), index=ww).groupby(level=0).sum()
        weekly = weekly.add(sums, fill_value=0).reindex(weeks, fill_value=0)
    a = weekly.to_numpy()
    rng = np.random.default_rng(42)
    means = [float(rng.choice(a, len(a), replace=True).mean()) for _ in range(repetitions)] if len(a) else []
    equity = r.cumsum()
    losses = float(-r[r<0].sum())
    return dict(trades=len(t), sum_r=float(r.sum()), mean_r=float(r.mean()) if len(r) else None,
        win_rate=float((r>0).mean()) if len(r) else None,
        profit_factor=float(r[r>0].sum())/losses if losses else None,
        closed_trade_max_drawdown_r=float((equity-equity.cummax().clip(lower=0)).min()) if len(r) else 0.,
        weeks=len(a), zero_net_weeks=int((a==0).sum()),
        mean_r_per_week=float(a.mean()) if len(a) else None,
        bootstrap_ci95=np.quantile(means,[.025,.975]).tolist() if means else None,
        bootstrap_seed=42, bootstrap_repetitions=repetitions,
        coverage_start=str(start), coverage_end_exclusive=str(end))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int)
    parser.add_argument('--start')
    parser.add_argument('--label', default='full')
    args = parser.parse_args()
    dest = OUT / ('reconstructed_' + args.label)
    dest.mkdir(exist_ok=False)
    before = hashes()
    dump(dest/'source_start.json', before)
    frame, spec, slip, audit = load()
    if args.start: frame = frame.loc[frame.index >= pd.Timestamp(args.start, tz='UTC')]
    if args.rows: frame = frame.iloc[:args.rows].copy()
    audit.update(evaluated_rows=len(frame), evaluated_start=str(frame.index.min()),
                 evaluated_end=str(frame.index.max()))
    dump(dest/'data_audit.json', audit)
    pc = PAConfig()
    pc = replace(pc, execution=replace(pc.execution, initial_equity=1e9, risk_cash=100., slippage=slip))
    cfg = ReconstructedConfig(pa_config=pc, close_at_end=True,
        entry_config=VideoEntryConfig(tick_size=spec['tick_size'], bar_duration='15min'))
    dump(dest/'frozen_config.json', dict(config=asdict(cfg), splits=SPLITS,
        warning='All historical data previously inspected. Retrospective, not blind. No parameter selection.',
        cases=['ema_fixed','context_fixed','context_managed','context_managed_2x'],
        costs='spread floor .20 and training ATR median*.02 per fill, doubled together for managed_2x',
        entry_configuration_source='outer pa_config explicitly overrides nested entry/management pa_config',
        fixed_target='10R for all cases, max holding bars identical'))
    base_spread = frame.spread.clip(lower=.20).to_numpy()
    frame['spread'] = base_spread
    summaries = []
    for background in ('ema', 'context'):
        gc.collect()
        started = time.perf_counter()
        actual = replace(cfg, background_mode=background, managed=False)
        features, ann, context, structure = prepare_reconstructed(frame, actual)
        prepare_seconds = time.perf_counter()-started
        print(json.dumps(dict(event='prepared', background=background, rows=len(frame),
            seconds=prepare_seconds, candidates=len(ann.signals)), default=str), flush=True)
        if context is not None:
            dump(dest/'context_counts.json', context.background.value_counts().to_dict())
        modes = [(False,1), (True,1), (True,2)] if background == 'context' else [(False,1)]
        for managed, multiplier in modes:
            label = background + ('_managed' if managed else '_fixed') + ('_2x' if multiplier == 2 else '')
            ex = replace(pc.execution, slippage=slip*multiplier)
            cc = replace(actual, managed=managed, pa_config=replace(pc, execution=ex))
            features['spread'] = base_spread*multiplier
            started = time.perf_counter()
            result = execute_reconstructed(features, ann, cc, context, structure)
            seconds = time.perf_counter()-started
            result.trades.to_csv(dest/(label+'_trades.csv'), index=False)
            # Candidate records remain complete in memory. Compact artifact excludes repeated evidence objects.
            result.signals.drop(columns=['evidence','context_evidence'], errors='ignore').to_csv(dest/(label+'_signals.csv'),index=False)
            times = pd.to_datetime(result.trades.exit_time, utc=True)
            tt = result.trades.copy()
            tt['year'] = times.dt.year
            tt.groupby(['year','setup']).r_multiple.agg(['count','sum','mean']).to_csv(dest/(label+'_year_setup.csv'))
            splits = {'full':(frame.index.min(), frame.index.max()+pd.Timedelta('15min')), **SPLITS}
            for name,(start,end) in splits.items():
                start = max(pd.Timestamp(start, tz='UTC') if isinstance(start,str) else start, frame.index.min())
                end = min(pd.Timestamp(end, tz='UTC') if isinstance(end,str) else end, frame.index.max()+pd.Timedelta('15min'))
                if start >= end: continue
                row = dict(case=label, split=name, **statistics(result.trades,start,end))
                summaries.append(row)
            dump(dest/(label+'_execution.json'), dict(summary=result.summary, execution_seconds=seconds,
                prepare_seconds=prepare_seconds, status_counts=result.signals.status.value_counts().to_dict(),
                status_reason_counts=result.signals.status_reason.value_counts().to_dict(),
                event_counts=ann.events.event.value_counts().to_dict()))
            dump(dest/'results.json', summaries)
            print(json.dumps(dict(case=label, seconds=seconds, trades=len(result.trades),
                sum_r=float(result.trades.r_multiple.sum())), default=str), flush=True)
            del result
        del features, ann, context, structure
    after = hashes()
    dump(dest/'source_end.json', dict(hashes=after, matches_start=before==after))
    pd.DataFrame(summaries).to_csv(dest/'results.csv', index=False)
    if before != after:
        raise RuntimeError('Source changed during run, results are not frozen')


if __name__ == '__main__':
    main()
