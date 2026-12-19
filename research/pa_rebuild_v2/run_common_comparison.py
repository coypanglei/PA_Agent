"""Local 5000-bar main-setup research comparison. No application settings or live IO."""
from __future__ import annotations
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent / '_pydeps'), str(Path(__file__).resolve().parent)]
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
import argparse
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from common_candidates import (normalize_input_frame, ledger_to_signals,
    execute_common_fixed, _session_allowed, SIGNAL_COLUMNS, _json_default)
from pa_engine.config import Params
from pa_engine.price_action.config import PAConfig, ExecutionConfig
from pa_engine.price_action.features import build_features
from pa_engine.price_action.video_entries import annotate_attempts, VideoEntryConfig

BEGIN, END = 352015, 357015
SLIPPAGE = 0.029318859692205983

def common_config():
    return PAConfig(execution=ExecutionConfig(initial_equity=1e9, risk_cash=100.,
        point_value=1., spread=.20, slippage=SLIPPAGE, commission_per_unit=0.,
        min_units=1e-8, unit_step=1e-8, max_units=1e9, max_holding_bars=40,
        daily_loss_fraction=.03, exit_on_opposite_strong=False,
        trail_structure=False, fill_risk_policy='resting_stop'))

def read_jsonl(path):
    # pandas' automatic date and integer inference is unsuitable for nested evidence.
    rows = [json.loads(v) for v in Path(path).read_text(encoding='utf-8').splitlines() if v.strip()]
    f = pd.DataFrame(rows)
    if 'time' in f:
        f['time'] = pd.to_datetime(f.time, utc=True)
    return f

def hash_files(paths):
    result = {}
    for p in paths:
        h = hashlib.sha256()
        with p.open('rb') as handle:
            for block in iter(lambda: handle.read(1024*1024), b''):
                h.update(block)
        result[str(p.relative_to(ROOT))] = h.hexdigest()
    return result

def common_masks(frame, params, begin=BEGIN, end=END):
    if params.session.skip_events:
        raise ValueError('pilot frozen for empty v064 event list')
    bars = np.arange(len(frame))
    window = (bars >= begin) & (bars < end)
    session = np.array([_session_allowed(params, int(t)+900000) for t in frame.ts])
    return pd.DataFrame(dict(global_bar=bars, window_allowed=window,
        session_allowed=session, event_blackout=False, eligible=window & session), index=frame.index)

def prepare_legacy(ledger, saved_filtered, frame, mask, begin=BEGIN, end=END):
    ledger = deepcopy(ledger)
    for row in ledger.to_dict('records'):
        bar = int(row['bar'])
        assert row['time'] == frame.index[bar]
        assert int(row['available_close']) == int(frame.ts.iloc[bar])+900000
        assert bool(row['session_allowed']) == bool(mask.session_allowed.iloc[bar])
        assert not row['event_blackout']
    gate = ledger.session_allowed.astype(bool) & ~ledger.event_blackout.astype(bool) & ~ledger.duplicate.astype(bool)
    gate &= ledger.bar.between(begin, end-1)
    raw = ledger_to_signals(ledger.loc[gate].copy(), group='raw')
    filtered = ledger_to_signals(ledger.loc[gate].copy(), group='filtered')
    assert set(filtered.signal_id) == set(saved_filtered.signal_id)
    for a, b in zip(filtered.sort_values('signal_id').to_dict('records'), saved_filtered.sort_values('signal_id').to_dict('records')):
        for key in ('bar','time','entry','stop','target','expiry_bar'):
            if key in ('entry','stop','target'):
                assert abs(a[key]-b[key]) <= 1e-9, (key,a[key],b[key])
            else:
                assert a[key] == b[key], (key,a[key],b[key])
    for q in (raw, filtered):
        q['expiry_bar'] = q.expiry_bar.clip(upper=end-1)
    ledger['common_raw_eligible'] = ledger.signal_id.isin(raw.signal_id)
    ledger['common_filtered_eligible'] = ledger.signal_id.isin(filtered.signal_id)
    return ledger, raw, filtered

def prepare_h2(annotations, mask, begin=BEGIN, end=END):
    ledger = deepcopy(annotations.signals.loc[annotations.signals.bar.between(begin,end-1)].copy())
    ledger['original_signal_id'] = ledger.signal_id.astype('int64')
    valid = ledger.stop.notna() & ledger.target.notna() & (ledger.initial_risk > 0)
    allowed = [bool(mask.eligible.iloc[int(i)]) for i in ledger.bar]
    ledger['common_selection_status'] = np.where(~ledger.trade_eligible.astype(bool), 'non_h2',
        np.where(~valid, 'invalid', np.where(allowed, 'submitted', 'session')))
    q = ledger.loc[ledger.common_selection_status.eq('submitted'), SIGNAL_COLUMNS].copy()
    q['evidence'] = [dict(deepcopy(v), original_signal_id=int(s), source='prospective_h2_ema')
                     for v,s in zip(q.evidence,q.signal_id)]
    q['expiry_bar'] = q.expiry_bar.clip(upper=end-1)
    return ledger, q

def run_group(frame, signals, *, begin=BEGIN, end=END, close_at_end=True, clip_expiry=True):
    # Full prehistory generated candidates/features, but positions start empty at begin.
    local = deepcopy(signals.loc[signals.bar.between(begin,end-1)].copy()).reset_index(drop=True)
    local['bar'] -= begin
    local['expiry_bar'] = (local.expiry_bar.clip(upper=end-1) if clip_expiry else local.expiry_bar)-begin
    f = frame.iloc[begin:end].copy()
    trades, final, summary = execute_common_fixed(f, local, common_config(), target_r=10., close_at_end=close_at_end)
    final['bar'] += begin
    final['expiry_bar'] += begin
    final['fill_bar'] = final.fill_bar+begin
    for col in ('entry_bar','exit_bar'):
        if col in trades:
            trades[col] += begin
    states = final.status.value_counts().to_dict()
    assert sum(states.values()) == len(signals.loc[signals.bar.between(begin,end-1)])
    assert final.signal_id.is_unique
    filled = set(final.loc[final.status.eq('filled'),'signal_id'])
    closed = set(trades.signal_id)
    opened = set() if summary['open_position'] is None else {summary['open_position']['signal_id']}
    assert filled == closed | opened
    assert not closed & opened
    assert (final.loc[final.status.eq('filled'),'fill_bar'] > final.loc[final.status.eq('filled'),'bar']).all()
    summary.update(submitted=len(final), status_counts=states, filled=len(filled), nonfilled=len(final)-len(filled),
        sum_r=float(trades.r_multiple.sum()) if len(trades) else 0.,
        mean_r=float(trades.r_multiple.mean()) if len(trades) else None,
        win_rate=float(trades.net_pnl.gt(0).mean()) if len(trades) else None,
        exit_reasons=trades.exit_reason.value_counts().to_dict() if len(trades) else {},
        signal_id_mapping_conserved=set(final.signal_id)==set(signals.loc[signals.bar.between(begin,end-1),'signal_id']))
    return trades, final, summary

def prefix_check(frame, groups, full, cut, begin=BEGIN):
    checks = {}
    for name, signals in groups.items():
        pt, ps, summary = run_group(frame, signals, begin=begin, end=cut, close_at_end=False, clip_expiry=False)
        ft, fs, _ = full[name]
        # Pending orders/open trades can resolve after cut. Compare only information known by cut.
        eligible = ps.status.ne('pending')
        a=ps.loc[eligible,['signal_id','status','status_reason','fill_bar']].sort_values('signal_id').reset_index(drop=True)
        b=fs.loc[fs.signal_id.isin(a.signal_id),a.columns].sort_values('signal_id').reset_index(drop=True)
        pd.testing.assert_frame_equal(a,b,check_dtype=False)
        cols=['signal_id','entry_bar','exit_bar','entry_price','exit_price','net_pnl','r_multiple','exit_reason']
        a=pt[cols].reset_index(drop=True)
        b=ft.loc[ft.exit_bar < cut,cols].reset_index(drop=True)
        pd.testing.assert_frame_equal(a,b,check_dtype=False)
        checks[name]=dict(equal=True, cut=cut, compared_resolved_signals=int(eligible.sum()),
            compared_closed_trades=len(pt), pending_at_cut=summary['pending_order'],
            open_at_cut=summary['open_position'] is not None)
    return checks

def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, default=_json_default, ensure_ascii=False), encoding='utf-8')

def run_pilot(out_prefix):
    out = Path(out_prefix)
    def artifact(suffix):
        return out.parent / (out.name+'_'+suffix)
    if list(out.parent.glob(out.name+'_*')):
        raise FileExistsError('output prefix already exists, choose a new common_comparison_* prefix')
    source = ROOT/'research/pa_rebuild_v2'
    bars_path=ROOT/'data/history/XAUUSD_M15.parquet'
    params_path=ROOT/'config/engine/params/v064.json'
    paths = sorted(set(list((ROOT/'pa_engine').rglob('*.py')) + [Path(__file__).resolve(),
        source/'test_common_comparison.py', source/'common_candidates.py', source/'test_common_candidates.py',
        source/'common_candidates_pilot_ledger.jsonl',source/'common_candidates_pilot_signals.jsonl',
        source/'common_candidates_pilot_summary.json',params_path,bars_path]))
    before = hash_files(paths)
    config = common_config()
    params = Params.model_validate(json.loads(params_path.read_text(encoding='utf-8')))
    frozen = dict(begin=BEGIN,end=END,source_hashes_before=before,params=params.model_dump(mode='json'),
        common_config=asdict(config), target_r=10., close_at_end=True,
        timestamp_policy='UTC bar OPEN, available at OPEN+15min, first fill next bar',
        session_policy='close timestamp offset from resolved v064, inclusive start exclusive end',
        background='sticky EMA research', frozen_at=datetime.now(timezone.utc).isoformat(),
        pydantic_version=__import__('pydantic').__version__, python_version=sys.version)
    write_json(artifact('freeze.json'),frozen)
    print('FROZEN sources and policy',flush=True)
    old_summary=json.loads((source/'common_candidates_pilot_summary.json').read_text(encoding='utf-8'))
    assert old_summary['prehistory_bars']==BEGIN and old_summary['evaluation_bars']==END-BEGIN
    for path,digest in old_summary['source_hashes_before'].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest
    raw = pd.read_parquet(bars_path).iloc[:END].copy()
    assert int(np.searchsorted(raw.ts.to_numpy(),pd.Timestamp('2024-01-01',tz='UTC').value//1_000_000))==BEGIN
    raw['spread']=raw.spread.fillna(20.).clip(lower=20.)
    frame=normalize_input_frame(raw,source_spread_unit='points',point=.01,tf_ms=900000)
    mask=common_masks(frame,params)
    ledger=read_jsonl(source/'common_candidates_pilot_ledger.jsonl')
    saved=read_jsonl(source/'common_candidates_pilot_signals.jsonl')
    old,old_raw,old_filtered=prepare_legacy(ledger,saved,frame,mask)
    assert len(old)==825 and len(old_filtered)==17
    print('Loaded old ledger',len(old),'raw common',len(old_raw),'filtered',len(old_filtered),flush=True)
    features=build_features(frame,config.features)
    # build_features intentionally retains only executable columns. Restore normalized audit metadata.
    features['ts']=frame.ts
    features.attrs.update(frame.attrs)
    vc=VideoEntryConfig(tick_size=.01,bar_duration='15min',pa_config=config)
    annotations=annotate_attempts(frame,config=vc)
    h2_ledger,h2=prepare_h2(annotations,mask)
    print('Full-prehistory EMA annotations ready',len(h2_ledger),'submitted',len(h2),flush=True)
    groups={'legacy_raw':old_raw,'legacy_filtered':old_filtered,'h2_ema':h2}
    results={name:run_group(features,q) for name,q in groups.items()}
    cut=BEGIN+2500
    pref=annotate_attempts(frame.iloc[:cut].copy(),config=vc).signals
    a=annotations.signals.loc[annotations.signals.bar<cut].reset_index(drop=True)
    pd.testing.assert_frame_equal(a,pref.reset_index(drop=True))
    checks=prefix_check(features,groups,results,cut)
    print('Prefix extraction and common execution checks passed',flush=True)
    old.to_json(artifact('legacy_ledger.jsonl'),orient='records',lines=True,date_format='iso')
    h2_ledger.to_json(artifact('h2_ledger.jsonl'),orient='records',lines=True,date_format='iso')
    annotations.events.loc[annotations.events.bar.between(BEGIN,END-1)].to_json(artifact('h2_events.jsonl'),orient='records',lines=True,date_format='iso')
    shared=features.iloc[BEGIN:END].copy()
    shared['global_bar']=np.arange(BEGIN,END)
    shared=shared.join(mask[['window_allowed','session_allowed','event_blackout','eligible']])
    shared.to_csv(artifact('shared_frame.csv'),index_label='utc_open')
    summaries={}
    for name,(trades,final,summary) in results.items():
        trades.to_json(artifact(name+'_trades.jsonl'),orient='records',lines=True,date_format='iso')
        final.to_json(artifact(name+'_signals.jsonl'),orient='records',lines=True,date_format='iso')
        summaries[name]=summary
    after=hash_files(paths)
    assert before==after, 'source/data/old input changed during pilot'
    report=dict(scope='Main setup candidate research comparison, not full production v064',
        evaluation_bars=END-BEGIN,prehistory_bars=BEGIN,first=str(frame.index[BEGIN]),last=str(frame.index[END-1]),
        execution_run=True,config=asdict(config),target_r=10.,session=params.session.model_dump(mode='json'),
        legacy_extraction_counts=old.status.value_counts().to_dict(),
        legacy_raw_selection_counts=dict(submitted=len(old_raw),excluded=len(old)-len(old_raw)),
        h2_selection_counts=h2_ledger.common_selection_status.value_counts().to_dict(),
        all_h2_candidates=len(h2_ledger),groups=summaries,execution_prefix_checks=checks,
        h2_full_prehistory_prefix_equal=True,h2_prefix_cut=cut,
        old_extraction_prefix_checks=old_summary['prefix_checks'],
        source_hashes_before=before,source_hashes_after=after,source_data_old_inputs_unchanged=True,
        common_frame_sha256=hashlib.sha256(artifact('shared_frame.csv').read_bytes()).hexdigest(),
        caveats=['retrospective 5000-bar pilot, no holdout or full-history ranking',
            'legacy main setups only, no account gates, reentry, same-zone suppression or production sizing',
            'old before stop has 2ATR make_signal floor, filtered may widen to 6ATR, H2 uses structure anchor',
            'shared bid-trigger executor, single position/pending, UTC daily guard, fixed cash risk',
            'signal session gate only, pending order may fill outside session within source lifetime',
            'spread points normalized once with .20 price floor, short spread adjusted once by executor'])
    write_json(artifact('summary.json'),report)
    print(json.dumps({k:report[k] for k in ('evaluation_bars','prehistory_bars','h2_selection_counts','groups','execution_prefix_checks')},default=_json_default,indent=2),flush=True)
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out-prefix',type=Path,required=True)
    args=parser.parse_args()
    if not args.out_prefix.name.startswith('common_comparison_'):
        parser.error('only new common_comparison_* outputs allowed')
    run_pilot(args.out_prefix)
