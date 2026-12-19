"""Standalone offline E19 semantics tests, without importing project parents."""
import importlib.util
import pathlib
import sys
from dataclasses import replace
import pandas as pd

PACKAGE = pathlib.Path(__file__).resolve().parent
ROOT = PACKAGE.parent.parent
spec = importlib.util.spec_from_file_location('video_test_pa', PACKAGE / '__init__.py',
    submodule_search_locations=[str(PACKAGE)])
pa = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pa
spec.loader.exec_module(pa)
from video_test_pa.video_entries import (VideoEntryConfig, annotate_attempts,
                                         run_video_entries, VERSION)


def fixture(side=1):
    # prior extreme 120, H1 at 3 and continuous 4, equal-high pause 5,
    # lower candidate 6 expires, fresh bearish candidate 7 triggers H2 at 8.
    high = [120, 116, 114, 115, 116, 116, 113, 112, 114, 115, 114, 116, 121, 118, 119]
    low = [100, 103, 102, 104, 105, 104, 103, 102, 105, 106, 105, 106, 110, 109, 110]
    op = [h-1 for h in high]
    cl = [h-2 for h in high]  # bearish signal AND bearish trigger candles are legal
    f = pd.DataFrame(dict(open=op, high=high, low=low, close=cl),
                     index=pd.date_range('2025-01-01', periods=len(high), freq='h'), dtype=float)
    if side == -1:
        f = pd.DataFrame(dict(open=300-f.open, high=300-f.low,
                             low=300-f.high, close=300-f.close), index=f.index)
    f.attrs.update(tick_size=.25, bar_duration='1h')
    context = pd.DataFrame(dict(direction=side, structure_anchor=99. if side == 1 else 201.), index=f.index)
    return f, context


def config(**kwargs):
    feature = pa.FeatureConfig(atr_period=2, ema_period=2, range_lookback=2,
                              efficiency_period=2, overlap_period=2)
    pc = pa.PAConfig(features=feature, execution=pa.ExecutionConfig(daily_loss_fraction=1.))
    return VideoEntryConfig(tick_size=.25, bar_duration='1h', pa_config=pc, **kwargs)


def assert_equal_prefix(full, prefix, n):
    for name in ('events', 'signals', 'states'):
        want = getattr(full, name)
        want = want[want.bar < n].reset_index(drop=True)
        got = getattr(prefix, name)
        got = got[got.bar < n].reset_index(drop=True)
        pd.testing.assert_frame_equal(got, want, check_dtype=False)


def test_semantics():
    for side in (1, -1):
        f, ctx = fixture(side)
        c = config()
        a = annotate_attempts(f, ctx, c)
        events, signals = a
        attempts = events[events.event == 'attempt_trigger']
        assert list(attempts.bar) == [3, 8, 11, 14], attempts[['bar', 'attempt_number']]
        assert list(attempts.attempt_number) == [1, 2, 3, 1]
        assert list(signals[signals.attempt_number == 2].bar) == [5, 6, 7]
        assert list(signals[signals.attempt_number == 1].bar) == [1, 2, 13]
        assert not signals.bar.isin([3, 4, 8, 9, 11, 14]).any()
        assert all(signals.expiry_bar == signals.bar+1)
        assert all(signals.available_close == signals.time+pd.Timedelta('1h'))
        assert all((signals.entry-(f.high.iloc[signals.bar].to_numpy() if side == 1 else f.low.iloc[signals.bar].to_numpy()))*side == .25)
        # candidate 6 is emitted with no future crossing. Candidate 7 exists
        # even in a prefix ending at its own close, before the H2 trigger.
        expired = events[(events.event == 'candidate_expired') & (events.bar == 7)]
        assert len(expired) == 1
        assert len(attempts[attempts.bar.isin([5, 6, 7])]) == 0
        for n in range(1, len(f)+1):
            assert_equal_prefix(a, annotate_attempts(f.iloc[:n], ctx.iloc[:n], c), n)
        altered = f.copy()
        altered.iloc[8:] = altered.iloc[8:]*1.1
        assert_equal_prefix(a, annotate_attempts(altered, ctx, c), 8)
        run = run_video_entries(f, c, context=ctx)
        assert set(run.signals.attempt_number) == {2}
        filled = run.signals[run.signals.status == 'filled']
        # Most recent candidate 7 must replace the expired candidate 6.
        assert len(filled) == 1 and int(filled.iloc[0].bar) == 7 and int(filled.iloc[0].fill_bar) == 8, run.signals[['bar', 'status', 'status_reason', 'fill_bar']]
        assert (run.signals.fill_bar.dropna() > run.signals.loc[run.signals.fill_bar.notna(), 'bar']).all()
        for n in (4, 7, 8, 9, 12):
            p = run_video_entries(f.iloc[:n], c, context=ctx.iloc[:n])
            pd.testing.assert_frame_equal(p.features, run.features.iloc[:n])
            pd.testing.assert_frame_equal(p.states, run.states.iloc[:n])
            pd.testing.assert_frame_equal(p.journal, run.journal[run.journal.bar < n].reset_index(drop=True), check_dtype=False)
            stable = [x for x in run.signals.columns if x not in ('status', 'status_reason', 'fill_bar', 'initial_risk')]
            pd.testing.assert_frame_equal(p.signals[stable], run.signals[run.signals.bar < n][stable].reset_index(drop=True), check_dtype=False)
            pd.testing.assert_frame_equal(p.trades, run.trades[run.trades.exit_bar < n].reset_index(drop=True), check_dtype=False)
    print('PASS long/short, bearish signal and trigger, strict crossing, equal pause, continuous one count, H2 pre-trigger candidates, repeated replacement, next-bar fills, untriggered candidates')
    print('PASS all-prefix and modified-suffix events/signals/states, execution prefix journals/features/decisions/trades')


def test_resets_and_validation():
    f, ctx = fixture()
    a = annotate_attempts(f, ctx, config(setup_expiry_bars=2))
    assert any(x.get('reason') == 'timeout' for x in a.events.evidence)
    broken = f.copy()
    broken.iloc[7, broken.columns.get_loc('low')] = 97.
    broken.iloc[7, broken.columns.get_loc('close')] = 98.
    a = annotate_attempts(broken, ctx, config())
    assert any(x.get('reason') == 'structure_invalidated' for x in a.events.evidence)
    changed = ctx.copy()
    changed.iloc[7, changed.columns.get_loc('direction')] = 0
    a = annotate_attempts(f, changed, config())
    assert any(x.get('reason') == 'context_change' for x in a.events.evidence)
    assert run_video_entries(f.iloc[:0], config()).signals.empty
    assert annotate_attempts(f.iloc[:0], config=config()).events.empty
    no_tick = f.copy()
    no_tick.attrs.clear()
    for call in (lambda: annotate_attempts(no_tick),
                 lambda: VideoEntryConfig(tick_size=0),
                 lambda: VideoEntryConfig(order_lifetime_bars=2),
                 lambda: VideoEntryConfig(bar_duration='NaT'),
                 lambda: annotate_attempts(f, ctx.assign(direction=True), config()),
                 lambda: annotate_attempts(f, ctx.iloc[:-1], config())):
        try:
            call()
        except ValueError:
            pass
        else:
            raise AssertionError('invalid configuration accepted')
    # PAConfig plus explicit instrument metadata and independent adapter config.
    r = run_video_entries(f, config().pa_config, video_config=config(), context=ctx)
    assert r.summary['source_version'] == VERSION
    plain = run_video_entries(f, config().pa_config)
    assert plain.summary['background_model'] == 'sticky_EMA_research'
    print('PASS new extreme reset, timeout, structure/context reset, empty input, instrument metadata validation, PAConfig API')


def main():
    test_semantics()
    test_resets_and_validation()
    print('PASS', VERSION, 'offline source-semantics tests, no profitability claim')


if __name__ == '__main__':
    main()
