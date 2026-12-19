"""Independent legacy main-setup research candidates, never a production replica.
No settings, cache, live, network, broker, trade reconstruction or import-time I/O.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, is_dataclass, replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

SIGNAL_COLUMNS = ['signal_id','bar','time','setup','side','entry','stop','target',
                  'expiry_bar','background','evidence','rule_ids','status',
                  'status_reason','fill_bar','initial_risk']
FILTER_NAMES = ('DowntrendWideLongFilter', 'VarianceRatioFilter', 'PaRangeTradeGate',
                'AtrFloorGate', 'RegimeSwitch', 'H1AlignGate')
SOURCE = 'legacy_v064_main_setup_filtered_research'
TERMINAL_EXTRACTION = {'session', 'event', 'duplicate', 'veto', 'stopcap',
                       'unsupported', 'invalid_geometry', 'pass'}


def normalize_input_frame(raw, *, source_spread_unit, point, tf_ms):
    """Normalize source points/price exactly once, retaining UTC ms and server time.

    Caller certifies that rows are closed bars. No history rebuilding occurs here.
    A missing spread is rejected instead of silently declaring it free.
    """
    if raw.attrs.get('spread_normalized'):
        raise ValueError('spread already normalized')
    if source_spread_unit not in ('points', 'price') or not np.isfinite(point) or point <= 0:
        raise ValueError('declare source_spread_unit points/price and positive point')
    if type(tf_ms) is not int or tf_ms <= 0:
        raise ValueError('tf_ms must be a positive integer')
    out = raw.copy(deep=True)
    if 'ts' not in out:
        if not isinstance(out.index, pd.DatetimeIndex) or out.index.tz is None:
            raise ValueError('require UTC epoch-ms ts or timezone-aware datetime index')
        out['ts'] = out.index.tz_convert('UTC').as_unit('ms').asi8
    if not pd.api.types.is_integer_dtype(out.ts):
        raise ValueError('source ts must be integer UTC epoch milliseconds')
    ts = out.ts.to_numpy(np.int64)
    if len(ts) == 0 or np.any(np.diff(ts) <= 0):
        raise ValueError('bar timestamps must be nonempty, unique and increasing')
    if np.any(np.abs(ts) < 100_000_000_000) or np.any(np.abs(ts) > 100_000_000_000_000):
        raise ValueError('ts must use epoch milliseconds')
    out.index = pd.to_datetime(ts, unit='ms', utc=True)
    cols = ['open','high','low','close','spread']
    if not np.isfinite(out[cols].to_numpy(float)).all() or (out.spread < 0).any():
        raise ValueError('finite OHLC and nonnegative finite spread required')
    if ((out.high < out[['open','close','low']].max(axis=1)) |
            (out.low > out[['open','close','high']].min(axis=1))).any():
        raise ValueError('invalid OHLC geometry')
    out['spread'] = out.spread.astype(float) * (point if source_spread_unit == 'points' else 1.0)
    out.attrs.update(spread_normalized=True, source_spread_unit=source_spread_unit,
                     spread_unit='price', point=float(point), tf_ms=tf_ms)
    return out


def barframe_from_normalized(frame, *, tick):
    """BarFrame spread always comes directly from normalized DF price spread."""
    from pa_engine.core.types import BarFrame
    _validate_frame(frame)
    return BarFrame(ts=frame.ts.to_numpy(np.int64, copy=True),
                    open=frame.open.to_numpy(float, copy=True),
                    high=frame.high.to_numpy(float, copy=True),
                    low=frame.low.to_numpy(float, copy=True),
                    close=frame.close.to_numpy(float, copy=True),
                    volume=frame.get('tick_volume', frame.get('volume', pd.Series(0., index=frame.index))).to_numpy(float),
                    spread=frame.spread.to_numpy(float, copy=True),
                    tf_ms=frame.attrs['tf_ms'], tick=float(tick),
                    ts_server=frame.ts_server.to_numpy(np.int64, copy=True) if 'ts_server' in frame else None)


def _validate_frame(frame):
    if frame.attrs.get('spread_unit') != 'price' or not frame.attrs.get('spread_normalized'):
        raise ValueError('use normalize_input_frame exactly once')
    if not isinstance(frame.index, pd.DatetimeIndex) or str(frame.index.tz) != 'UTC':
        raise ValueError('frame index must be UTC bar OPEN')
    if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
        raise ValueError('unordered or duplicate timestamps')
    if not np.array_equal(frame.index.as_unit('ms').asi8, frame.ts.to_numpy(np.int64)):
        raise ValueError('UTC index and source ts disagree')


def expiry_bar_for_timestamp(open_ts, expires_ts):
    """Inclusive last execution bar whose OPEN is strictly less than expires_ts.

    searchsorted handles weekend/other gaps. -1 means no input bar can fill.
    The source expiry is retained separately because this index clips to input.
    """
    ts = np.asarray(open_ts, dtype=np.int64)
    if len(ts) and np.any(np.diff(ts) <= 0):
        raise ValueError('unordered or duplicate open timestamps')
    return int(np.searchsorted(ts, int(expires_ts), side='left') - 1)


def stable_candidate_id(*parts):
    # 52 bits remain exact in double-backed consumers as well as Python int.
    payload = json.dumps(parts, ensure_ascii=True, separators=(',', ':'), default=str)
    return int.from_bytes(hashlib.sha256(payload.encode()).digest()[:7], 'big') >> 4


def build_statefree_filters(params):
    """Direct six-factory construction in build_llm order. No cache is created."""
    if (params.llm.veto, params.llm.context, params.llm.tp1) != ('off','off','off'):
        raise ValueError('all three LLM modes must explicitly be off')
    for name in ('vol_state','session_state','bos_state','kelly_gate','pattern_gate','pa_tradability'):
        obj = getattr(params, name, None)
        if obj is not None and getattr(obj, 'enabled', False):
            raise ValueError('unsupported extra gate enabled: ' + name)
    if params.big_cycle.enabled:
        raise ValueError('trade-feedback big_cycle unsupported')
    from pa_engine.setups.downtrend_wide import build_downtrend_wide
    from pa_engine.setups.vr_state import build_vr_filter
    from pa_engine.setups.pa_range_gate import build_pa_range_gate
    from pa_engine.setups.pa_atr_floor import build_atr_floor
    from pa_engine.setups.regime_switch import build_regime_switch
    from pa_engine.setups.h1_align import build_h1_align
    chain = [factory(params) for factory in (build_downtrend_wide, build_vr_filter,
             build_pa_range_gate, build_atr_floor, build_regime_switch, build_h1_align)]
    if tuple(type(x).__name__ for x in chain) != FILTER_NAMES:
        raise ValueError('v064 six-filter chain must all be enabled in original order')
    return chain


def _snapshot(sig):
    return deepcopy(asdict(sig) if is_dataclass(sig) else vars(sig))


def _session_allowed(params, close_ts):
    s = params.session
    def minute(v):
        h, m = v.split(':')
        return int(h) * 60 + int(m)
    local = int(((int(close_ts) + s.tz_offset_hours * 3_600_000) // 60_000) % 1440)
    start, end = minute(s.entry_start), minute(s.entry_end)
    inside = start <= local < end if start <= end else local >= start or local < end
    return bool(inside and (not s.flat_at or local < minute(s.flat_at)))


def extract_legacy_main_candidates(bars, features, params, filters=None, *,
        normalized_frame, warmup_bars=300, start_bar=None, end_bar=None,
        target_r=10.0, scan_fn=None, event_gate=None):
    """Return one immutable-evidence ledger row per raw scan result and stop signals.

    Raw means after setup's own enabled/regime/always-in/make_signal constraints.
    Scan runs even outside session so gate rejections remain visible in the ledger.
    No account, same-zone position, pending replacement, sizing or reentry state.
    scan_fn/event_gate and arbitrary filters are injection seams for unit tests only.
    """
    _validate_frame(normalized_frame)
    if len(bars.ts) != len(normalized_frame) or not np.array_equal(bars.ts, normalized_frame.ts):
        raise ValueError('bars and normalized frame must exactly align')
    if not np.array_equal(np.asarray(bars.spread), normalized_frame.spread.to_numpy()):
        raise ValueError('BarFrame spread must equal normalized price spread')
    if bars.tf_ms != normalized_frame.attrs['tf_ms']:
        raise ValueError('bar duration mismatch')
    if not np.isfinite(target_r) or target_r <= 0:
        raise ValueError('target_r must be finite and positive')
    injected = scan_fn is not None
    if not injected:
        from pa_engine.setups.base import Ctx
        from pa_engine.setups.library import scan
        scan_fn = scan
        ctx = Ctx(bars=bars, f=features, p=params)
    else:
        ctx = SimpleNamespace(bars=bars, f=features, p=params)
    chain = build_statefree_filters(params) if filters is None else list(filters)
    if not injected and tuple(type(x).__name__ for x in chain) != FILTER_NAMES:
        raise ValueError('real extraction requires the exact six-filter chain')
    start = max(int(warmup_bars), int(start_bar) if start_bar is not None else 0)
    end = min(len(bars.ts), int(end_bar) if end_bar is not None else len(bars.ts))
    rows, ids = [], set()
    for i in range(start, end):
        close_ts = int(bars.ts[i]) + bars.tf_ms
        session_ok = _session_allowed(params, close_ts)
        event_bad = False
        if session_ok and params.session.skip_events:
            if event_gate is None:
                from pa_engine.data.event_calendar import is_blackout_day
                event_gate = is_blackout_day
            event_bad = bool(event_gate(close_ts, params.session.skip_events, params.session.tz_offset_hours))
        seen = set()
        for ordinal, original in enumerate(scan_fn(ctx, i)):
            sig = deepcopy(original)
            raw = _snapshot(sig)
            if int(sig.ts) != close_ts:
                raise ValueError('legacy Signal.ts must equal source OPEN + explicit duration')
            sid = stable_candidate_id('legacy_main', int(bars.ts[i]), sig.setup, int(sig.side), ordinal, str(sig.id))
            if sid in ids:
                raise ValueError('surrogate id collision')
            ids.add(sid)
            key = (sig.setup, sig.side, round(float(sig.entry), 5), round(float(sig.stop), 5))
            duplicate = key in seen
            trace, reason = [], ''
            if not session_ok:
                status, reason = 'session', 'outside_session'
            elif event_bad:
                status, reason = 'event', 'event_blackout'
            elif duplicate:
                status, reason = 'duplicate', 'duplicate_signal'
            else:
                seen.add(key)
                status = 'pass'
                for flt in chain:
                    before = _snapshot(sig)
                    veto = flt(sig, ctx, i)
                    trace.append(dict(filter=type(flt).__name__, before=before,
                                      after=_snapshot(sig), veto=deepcopy(veto)))
                    if veto:
                        status, reason = 'veto', str(veto)
                        break
                if status == 'pass':
                    atr = float(features.atr[i])
                    cap = float(sig.meta.get('max_stop_atr', params.setups.max_stop_atr))
                    if not atr > 0 or abs(float(sig.entry)-float(sig.stop)) > cap * atr + 1e-9:
                        status, reason = 'stopcap', 'stop_too_wide'
            supported = sig.entry_type == 'stop'
            if status == 'pass' and not supported:
                status, reason = 'unsupported', 'entry_type_' + str(sig.entry_type)
            risk = int(sig.side) * (float(sig.entry)-float(sig.stop))
            if status == 'pass' and (sig.side not in (-1,1) or not np.isfinite(risk) or risk <= 0):
                status, reason = 'invalid_geometry', 'nonpositive_or_invalid_directional_risk'
            rows.append(dict(signal_id=sid, legacy_id=str(original.id), bar=i,
                time=normalized_frame.index[i], available_close=close_ts,
                expires_ts=int(sig.expires_ts), expiry_bar=expiry_bar_for_timestamp(bars.ts, sig.expires_ts),
                ordinal=ordinal, setup=sig.setup, side=int(sig.side), entry_type=sig.entry_type,
                entry=float(sig.entry), stop=float(sig.stop), target=float(sig.entry)+int(sig.side)*target_r*abs(float(sig.entry)-float(sig.stop)),
                status=status, status_reason=reason, raw=True, duplicate=duplicate,
                session_allowed=session_ok, event_blackout=event_bad, supported=supported,
                before=raw, after=_snapshot(sig), filter_trace=deepcopy(trace), target_r=float(target_r)))
    ledger = pd.DataFrame(rows)
    if ledger.empty:
        ledger = pd.DataFrame(columns=['signal_id','legacy_id','bar','time','available_close','expires_ts',
            'expiry_bar','ordinal','setup','side','entry_type','entry','stop','target','status','status_reason',
            'raw','duplicate','session_allowed','event_blackout','supported','before','after','filter_trace','target_r'])
    ledger.attrs.update(source=SOURCE, filters=[type(f).__name__ for f in chain],
                        params=deepcopy(params.model_dump(mode='json')) if hasattr(params, 'model_dump') else None,
                        normalization=deepcopy(normalized_frame.attrs), start_bar=start, end_bar=end)
    signals = ledger_to_signals(ledger)
    assert len(ledger) == sum(int((ledger.status == s).sum()) for s in TERMINAL_EXTRACTION)
    return ledger, signals


def ledger_to_signals(ledger, *, group='filtered'):
    """Raw is an explicit separate ablation, retaining duplicates and gate vetoes."""
    if group not in ('filtered','raw'):
        raise ValueError('group must be filtered or raw')
    rows = []
    for row in ledger.to_dict('records'):
        q = row['after'] if group == 'filtered' else row['before']
        if group == 'filtered' and row['status'] != 'pass':
            continue
        risk = int(q['side']) * (float(q['entry']) - float(q['stop']))
        if q['entry_type'] != 'stop' or q['side'] not in (-1,1) or not np.isfinite(risk) or risk <= 0:
            continue
        evidence = deepcopy(row)
        evidence.update(source=SOURCE if group == 'filtered' else 'legacy_v064_main_setup_raw_research',
                        legacy_id=row['legacy_id'], quote_policy='common_bid_trigger',
                        legacy_tp1=q['tp1'], legacy_tp_remote=q['tp_remote'])
        rows.append(dict(signal_id=int(row['signal_id']), bar=int(row['bar']), time=row['time'],
            setup=q['setup'], side=int(q['side']), entry=float(q['entry']), stop=float(q['stop']),
            target=float(q['entry'])+int(q['side'])*row['target_r']*abs(float(q['entry'])-float(q['stop'])),
            expiry_bar=int(row['expiry_bar']), background=q['meta'].get('regime','unknown'),
            evidence=evidence, rule_ids=('RESEARCH.LEGACY_MAIN', 'RESEARCH.FIXED_10R'),
            status='pending', status_reason='', fill_bar=np.nan, initial_risk=np.nan))
    return pd.DataFrame(rows, columns=SIGNAL_COLUMNS)


def execute_common_fixed(frame, signals, config, *, target_r=10.0, close_at_end=False):
    """Same entry point for legacy or prospective H2. Explicit caller cost/risk config.

    Targets are set at signal close using candidate entry and structural bid stop.
    Executor owns short spread adjustment, sizing, fills and terminal statuses.
    """
    from pa_engine.price_action.execution import execute
    _validate_frame(frame)
    if config.execution.exit_on_opposite_strong or config.execution.trail_structure:
        raise ValueError('common fixed execution requires opposite exit and trailing off')
    if config.execution.risk_cash is None:
        raise ValueError('declare common fixed cash risk in config')
    q = deepcopy(signals)
    if 'entry_type' in q and not q.entry_type.eq('stop').all():
        raise ValueError('only stop entries supported')
    if q.signal_id.duplicated().any():
        raise ValueError('signal ids must be unique')
    q['evidence'] = [deepcopy(v) for v in q.evidence]
    for idx, r in q.iterrows():
        if int(r.bar) < 0 or int(r.bar) >= len(frame) or r.time != frame.index[int(r.bar)]:
            raise ValueError('signal bar/time must align to UTC bar OPEN')
        q.at[idx, 'evidence']['source_target'] = float(r.target)
        q.at[idx, 'evidence']['common_target_r'] = float(target_r)
        q.at[idx, 'evidence']['quote_policy'] = 'common_bid_trigger'
        q.at[idx, 'target'] = float(r.entry)+int(r.side)*target_r*abs(float(r.entry)-float(r.stop))
    return execute(frame, q, config, close_at_end=close_at_end, management_plan=None)


def _json_default(obj):
    if isinstance(obj, (np.integer, np.floating, np.bool_)):
        return obj.item()
    if isinstance(obj, (pd.Timestamp, Path)):
        return str(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(type(obj).__name__)


def run_pilot(*, bars_path, params_path, out_dir, year=2024, max_bars=5000):
    """Local candidate-only pilot. Full prior history warms features and HTF gates.

    Recompute original feature prefixes at two candidate-bearing cuts. No executor
    performance run occurs here, and all emitted paths use common_candidates_*.
    """
    from pa_engine.config import Params
    from pa_engine.features.compute import compute_features
    if not 1 <= max_bars <= 5000:
        raise ValueError('pilot limited to 5000 evaluation bars')
    p = Params.model_validate(json.loads(Path(params_path).read_text(encoding='utf-8')))
    p = p.model_copy(deep=True)
    p.llm.veto = p.llm.context = p.llm.tp1 = 'off'
    source_paths = [Path(__file__).resolve().parents[2]/v for v in (
        'pa_engine/setups/library.py', 'pa_engine/setups/base.py', 'pa_engine/engine/core.py',
        'pa_engine/features/compute.py', 'pa_engine/price_action/execution.py',
        *('pa_engine/setups/'+v+'.py' for v in ('downtrend_wide','vr_state','pa_range_gate','pa_atr_floor','regime_switch','h1_align')))]
    hashes_before = {str(v): hashlib.sha256(v.read_bytes()).hexdigest() for v in source_paths}
    raw = pd.read_parquet(bars_path)
    begin = int(np.searchsorted(raw.ts.to_numpy(), pd.Timestamp(f'{year}-01-01', tz='UTC').value//1_000_000))
    end = min(len(raw), begin+max_bars)
    raw = raw.iloc[:end].copy()
    missing_spread = int(raw.spread.isna().sum())
    evaluation_missing_spread = int(raw.iloc[begin:].spread.isna().sum())
    # Frozen common .20 price floor, applied as source points before the single
    # normalization. This also floors zero spread, never sample-fit a floor.
    source_zero_spread = int(raw.spread.eq(0).sum())
    raw['spread'] = raw.spread.fillna(20.0).clip(lower=20.0)
    if 'ts_server' in raw and raw.ts_server.isna().any():
        raise ValueError('pilot requires complete original ts_server when present')
    f = normalize_input_frame(raw, source_spread_unit='points', point=.01, tf_ms=900000)
    b = barframe_from_normalized(f, tick=.01)
    features = compute_features(b, p.features, p.regime)
    ledger, signals = extract_legacy_main_candidates(b, features, p, normalized_frame=f,
        start_bar=begin, end_bar=end)
    if ledger.empty:
        raise AssertionError('pilot yielded no raw candidates')
    candidates = sorted(set(ledger.bar.astype(int)))
    cuts = sorted(set((candidates[len(candidates)//2]+1, candidates[-1]+1)))
    prefix_checks = []
    compare_cols = ['signal_id','legacy_id','bar','entry','stop','target','status','status_reason','before','after','filter_trace']
    for cut in cuts:
        bf = b.slice(0, cut)
        ff = f.iloc[:cut].copy()
        pf = compute_features(bf, p.features, p.regime)
        pl, _ = extract_legacy_main_candidates(bf, pf, p, normalized_frame=ff, start_bar=begin)
        full_rows = ledger.loc[ledger.bar < cut, compare_cols].to_dict('records')
        prefix_rows = pl[compare_cols].to_dict('records')
        # Stable JSON handles NaNs consistently and compares complete filter snapshots.
        same = json.dumps(full_rows, sort_keys=True, default=_json_default) == json.dumps(prefix_rows, sort_keys=True, default=_json_default)
        prefix_checks.append(dict(cut=cut, rows=len(pl), equal=same))
        if not same:
            raise AssertionError('candidate prefix mismatch at ' + str(cut))
    out = Path(out_dir)
    summary = dict(scope='legacy main setup statefree research, not production replica',
        evaluation_bars=end-begin, prehistory_bars=begin, warmup_bars=300,
        first=str(f.index[begin]), last=str(f.index[-1]), input_rows=len(f),
        raw_candidates=len(ledger), filtered_stop_signals=len(signals),
        extraction_status_counts=ledger.status.value_counts().to_dict(),
        veto_reasons=ledger.loc[ledger.status.eq('veto'),'status_reason'].value_counts().to_dict(),
        filters=list(FILTER_NAMES), prefix_checks=prefix_checks, target_r=10.0,
        execution_run=False, normalization=f.attrs,
        missing_spread_policy=dict(source_missing_rows=missing_spread, evaluation_missing_rows=evaluation_missing_spread, source_zero_rows=source_zero_spread, fixed_price_fallback=.20, price_floor=.20, source_floor_points=20.0),
        source_hashes_before=hashes_before,
        source_hashes_after={str(v): hashlib.sha256(v.read_bytes()).hexdigest() for v in source_paths},
        legacy_compute_spread_use='compute_features does not consume spread; filters receive normalized price spread',
        params=p.model_dump(mode='json'),
        time_policy='source UTC ms; index bar OPEN; available close=OPEN+900000; expiry OPEN<expires',
        caveat='retrospective short candidate pilot only; no full performance comparison')
    ledger.to_json(out/'common_candidates_pilot_ledger.jsonl', orient='records', lines=True, date_format='iso')
    signals.to_json(out/'common_candidates_pilot_signals.jsonl', orient='records', lines=True, date_format='iso')
    (out/'common_candidates_pilot_summary.json').write_text(json.dumps(summary, indent=2, default=_json_default), encoding='utf-8')
    return {k:v for k,v in summary.items() if k != 'params'}


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot', action='store_true')
    parser.add_argument('--bars-path', type=Path)
    parser.add_argument('--params-path', type=Path)
    parser.add_argument('--out-dir', type=Path, default=Path(__file__).parent)
    args = parser.parse_args()
    if not args.pilot or not args.bars_path or not args.params_path:
        parser.error('explicit --pilot --bars-path --params-path required')
    print(json.dumps(run_pilot(bars_path=args.bars_path, params_path=args.params_path,
                              out_dir=args.out_dir), default=_json_default, indent=2))
