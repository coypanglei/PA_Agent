"""Independent unittest script. Run python -I this_file.py, never pytest."""
import importlib.util
import pathlib
import sys
import types
import unittest
from dataclasses import replace
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACKAGE = '_isolated_managed_pa'
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = [str(ROOT / 'pa_engine' / 'price_action')]
sys.modules[PACKAGE] = pkg
for name in ('config', 'types', 'structural', 'strategy', 'execution', 'managed_execution'):
    spec = importlib.util.spec_from_file_location(PACKAGE + '.' + name, pathlib.Path(pkg.__path__[0]) / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
m = sys.modules[PACKAGE + '.managed_execution']
cfg = sys.modules[PACKAGE + '.config']
types_pa = sys.modules[PACKAGE + '.types']


def frame(n=9):
    f = pd.DataFrame(dict(open=[10.]*n, high=[11.]*n, low=[9.5]*n, close=[10.5]*n),
                     index=pd.date_range('2025-01-01', periods=n, freq='h'))
    f['ready'] = True
    f['atr'] = 1.
    return f


def annotations(f, events=None):
    events = events or {}
    return pd.DataFrame({'events': [tuple(events.get(i, ())) for i in range(len(f))]}, index=f.index)


def event(i, eid, kind, side, **kwargs):
    return dict(available_bar=i, confirmed_bar=i, event_id=eid, kind=kind, side=side, **kwargs)


def protection(f):
    return annotations(f, {2: [event(2, 1, 'pivot_confirmed', 1, pivot_bar=1, price=11., atr=1.)],
        4: [event(4, 2, 'pivot_confirmed', -1, pivot_bar=3, price=9.8, atr=1.)],
        5: [event(5, 3, 'pivot_protected', 1, pivot_bar=3, price=9.8, source_event_ids=(1, 2))]})


def signal(f, side=1, bar=0):
    q = dict(signal_id=0, bar=bar, time=f.index[bar], setup='test', side=side,
             entry=10.6 if side==1 else 9.9, stop=9. if side==1 else 11.5,
             target=20. if side==1 else 0., expiry_bar=bar+2, background='narrow_channel',
             evidence={}, rule_ids=('TEST',), status='pending', status_reason='', fill_bar=None, initial_risk=1.)
    return pd.DataFrame([q], columns=types_pa.SIGNAL_COLUMNS)


def config(**kwargs):
    base = cfg.PAConfig(execution=cfg.ExecutionConfig(risk_cash=100, daily_loss_fraction=1., max_holding_bars=100, **kwargs))
    return m.ManagementConfig(pa_config=base)


class PlannerTests(unittest.TestCase):
    def test_confirmation_and_next_bar_clock(self):
        f=frame(); f.loc[f.index[5], ['open','high','low','close']]=[10.,12.,9.4,11.9]
        p=m.build_management_plan(f, structure=protection(f))
        self.assertTrue(p.long_stop.iloc[:5].isna().all())
        self.assertAlmostEqual(p.long_stop.iloc[5],9.7)
        self.assertEqual(p.effective_bar.iloc[5],6)
        self.assertEqual(p.long_stop_event_ids.iloc[5],(1,2,3))
        self.assertTrue((p.long_stop.dropna().diff().dropna()>=0).all())

    def test_weak_break_waits_and_no_per_bar_trailing(self):
        f=frame(); f.loc[f.index[5], ['open','high','low','close']]=[11.1,12.,10.8,11.3]
        f.loc[f.index[6], ['open','high','low','close']]=[10.8,12.,10.7,11.95]
        p=m.build_management_plan(f, structure=protection(f))
        self.assertTrue(pd.isna(p.long_stop.iloc[5]))
        self.assertAlmostEqual(p.long_stop.iloc[6],9.7)
        self.assertAlmostEqual(p.long_stop.iloc[8],9.7)

    def test_all_prefixes_and_future_perturbation(self):
        f=frame(); f.loc[f.index[5], ['open','high','low','close']]=[10.,12.,9.4,11.9]
        a=protection(f); full=m.build_management_plan(f,structure=a)
        for n in range(1,len(f)+1):
            pd.testing.assert_frame_equal(full.iloc[:n],m.build_management_plan(f.iloc[:n],structure=a.iloc[:n]))
        changed=f.copy(); changed.iloc[7:, :4]=[90.,100.,80.,95.]
        pd.testing.assert_frame_equal(full.iloc[:7],m.build_management_plan(changed,structure=a).iloc[:7])

    def test_auto_structure_prefixes(self):
        f=frame(20)
        full=m.build_management_plan(f)
        for n in range(1,len(f)+1):
            pd.testing.assert_frame_equal(full.iloc[:n],m.build_management_plan(f.iloc[:n]))

    def test_bad_confirmation_clock_and_backfilled_protection(self):
        f=frame(); a=protection(f)
        a.at[f.index[5],'events']=(event(4,3,'pivot_protected',1,pivot_bar=3,price=9.8,source_event_ids=(1,2)),)
        with self.assertRaises(ValueError): m.build_management_plan(f,structure=a)
        a=protection(f); a.at[f.index[5],'events']=(event(5,3,'pivot_protected',1,pivot_bar=3,price=9.8,source_event_ids=(1,999)),)
        with self.assertRaises(ValueError): m.build_management_plan(f,structure=a)

    def test_phase_obstacles_and_narrow_pullback(self):
        f=frame(); ctx=pd.DataFrame({'phase':['range','broad_channel']+['narrow_channel']*7,'obstacle_long':[12.]*9,'obstacle_short':[8.]*9},index=f.index)
        p=m.build_management_plan(f,ctx,annotations(f))
        self.assertEqual(p.long_target.iloc[:2].tolist(),[12.,12.])
        self.assertTrue(p.long_target.iloc[2:].isna().all())
        self.assertFalse(p.long_exit.any())
        self.assertTrue(p.long_stop.isna().all())

    def test_opposite_break_and_protection_failure_ids(self):
        f=frame(); a=annotations(f,{5:[event(5,8,'protected_structure_break',-1,source_event_ids=(3,))]})
        p=m.build_management_plan(f,structure=a)
        self.assertTrue(p.long_exit.iloc[5]); self.assertFalse(p.short_exit.any())
        self.assertEqual(p.long_exit_event_ids.iloc[5],(3,8))
        self.assertEqual(p.effective_bar.iloc[5],6)

    def test_mirror_protection(self):
        f=frame(); f.loc[f.index[5],['open','high','low','close']]=[10.,12.,9.4,11.9]
        a=protection(f); original=m.build_management_plan(f,structure=a)
        mirror=f.copy(); mirror['open']=-f.open; mirror['close']=-f.close; mirror['high']=-f.low; mirror['low']=-f.high
        b=annotations(f)
        for i,evs in enumerate(a.events):
            b.at[f.index[i],'events']=tuple(dict(e,side=-e['side'],price=-e['price']) for e in evs)
        out=m.build_management_plan(mirror,structure=b)
        pd.testing.assert_series_equal(out.short_stop,-original.long_stop,check_names=False)

    def test_opposite_strong_break_requires_strength(self):
        f=frame(); a=annotations(f,{5:[event(5,8,'mtr_opposite_break',-1,source_event_ids=(3,))]})
        weak=m.build_management_plan(f,structure=a)
        self.assertFalse(weak.long_exit.any())
        f.loc[f.index[5],['open','high','low','close']]=[11.,11.1,8.,8.1]
        strong=m.build_management_plan(f,structure=a)
        self.assertTrue(strong.long_exit.iloc[5])
        self.assertEqual(strong.long_reason.iloc[5],'opposite_strong_break')
        self.assertEqual(strong.long_exit_event_ids.iloc[5],(3,8))

    def test_invalidated_protection_not_reused(self):
        f=frame(); f.loc[f.index[5],['open','high','low','close']]=[10.,12.,9.4,11.9]
        a=protection(f)
        a.at[f.index[6],'events']=(event(6,4,'protected_structure_break',-1,source_event_ids=(3,)),)
        f.loc[f.index[7],['open','high','low','close']]=[10.,12.,9.4,11.9]
        p=m.build_management_plan(f,structure=a)
        self.assertAlmostEqual(p.long_stop.iloc[5],9.7)
        self.assertTrue(p.long_stop.iloc[6:].isna().all())

    def test_second_cycle_can_rebuild_lower_protection(self):
        f=frame(14); f.loc[f.index[5],['open','high','low','close']]=[10.,12.,9.4,11.9]
        a=protection(f)
        a.at[f.index[6],'events']=(event(6,4,'protected_structure_break',-1,source_event_ids=(3,)),)
        a.at[f.index[8],'events']=(event(8,5,'pivot_confirmed',1,pivot_bar=7,price=9.,atr=1.),)
        a.at[f.index[10],'events']=(event(10,6,'pivot_confirmed',-1,pivot_bar=9,price=7.8,atr=1.),)
        a.at[f.index[11],'events']=(event(11,7,'pivot_protected',1,pivot_bar=9,price=7.8,source_event_ids=(5,6)),)
        f.loc[f.index[11],['open','high','low','close']]=[8.,10.,7.9,9.9]
        p=m.build_management_plan(f,structure=a)
        self.assertAlmostEqual(p.long_stop.iloc[5],9.7)
        self.assertTrue(p.long_stop.iloc[6:11].isna().all())
        self.assertAlmostEqual(p.long_stop.iloc[11],7.7)
        self.assertEqual(p.long_stop_event_ids.iloc[11],(5,6,7))

    def test_confirmed_slow_pivot_obstacle(self):
        f=frame(); ctx=pd.DataFrame({'background':['broad_channel']*9,
            'evidence':[{'last_slow_high':{'event_id':21,'price':12.,'confirmed_bar':2}} for _ in range(9)]},index=f.index)
        p=m.build_management_plan(f,ctx,annotations(f))
        self.assertTrue(p.long_target.iloc[:2].isna().all())
        self.assertEqual(p.long_target.iloc[2],12.)
        self.assertEqual(p.long_target_event_ids.iloc[2],(21,))

    def test_boolean_structural_clocks_rejected(self):
        f=frame(); a=annotations(f,{1:[event(True,1,'initial_direction',1)]})
        with self.assertRaises(ValueError): m.build_management_plan(f,structure=a)
        a=annotations(f,{2:[event(2,1,'pivot_confirmed',1,pivot_bar=True,price=11.,atr=1.)]})
        with self.assertRaises(ValueError): m.build_management_plan(f,structure=a)

    def test_empty_validation(self):
        f=frame(0)
        self.assertTrue(m.build_management_plan(f,structure=annotations(f)).empty)
        for kw in ({'strong_close':.4},{'stop_buffer_atr':True},{'mode':'unknown'}):
            with self.assertRaises(ValueError): m.ManagementConfig(**kw)


class ExecutionTests(unittest.TestCase):
    def test_fixed_gap_costs_loss_beyond_one_r(self):
        f=frame(4); f.loc[f.index[1],['open','high','low','close']]=[13.,14.,12.,13.]
        f.loc[f.index[2],['open','high','low','close']]=[7.,8.,6.,7.]
        c=replace(config(spread=.1,slippage=.1,commission_per_unit=.05),mode='fixed')
        trades,signals,_=m.execute_managed(f,signal(f),c)
        t=trades.iloc[0]
        self.assertEqual(signals.status.iloc[0],'filled'); self.assertLess(t.r_multiple,-1.)
        self.assertAlmostEqual(t.entry_price,13.2); self.assertAlmostEqual(t.exit_price,6.9)
        self.assertAlmostEqual(t.net_pnl,((6.9-13.2)-.1)*t.units)
        self.assertAlmostEqual(t.r_multiple,t.net_pnl/t.planned_risk_cash)

    def test_stop_next_bar_and_original_denominator(self):
        f=frame(); f.loc[f.index[5],['open','high','low','close']]=[10.,12.,9.4,11.9]
        f.loc[f.index[6],['open','high','low','close']]=[10.5,11.,9.6,10.]
        c=config(); q=signal(f)
        managed,_,_=m.execute_managed(f,q,c,structure=protection(f))
        fixed,_,_=m.execute_managed(f,q,replace(c,mode='fixed'),close_at_end=True)
        self.assertEqual(managed.exit_bar.iloc[0],6); self.assertAlmostEqual(managed.exit_price.iloc[0],9.7)
        self.assertEqual(managed.units.iloc[0],fixed.units.iloc[0]); self.assertEqual(managed.planned_risk_cash.iloc[0],fixed.planned_risk_cash.iloc[0])
        self.assertIn('management_events',managed.evidence.iloc[0])

    def test_range_target_next_bar_and_narrow_holds(self):
        f=frame(5); f.loc[f.index[3],['open','high','low','close']]=[10.5,12.,10.,11.]
        ctx=pd.DataFrame({'phase':['range']*5,'obstacle_long':[11.5]*5},index=f.index)
        a=annotations(f)
        trades,_,_=m.execute_managed(f,signal(f),config(),ctx,a)
        self.assertEqual(trades.exit_bar.iloc[0],3); self.assertAlmostEqual(trades.exit_price.iloc[0],11.5)
        ctx['phase']='narrow_channel'
        trades,_,summary=m.execute_managed(f,signal(f),config(),ctx,a)
        self.assertTrue(trades.empty); self.assertIsNotNone(summary['open_position'])

    def test_exit_next_open(self):
        f=frame(5); a=annotations(f,{2:[event(2,9,'protected_structure_break',-1,source_event_ids=(8,))]})
        trades,_,_=m.execute_managed(f,signal(f),config(),structure=a)
        self.assertEqual(trades.exit_bar.iloc[0],3); self.assertEqual(trades.exit_reason.iloc[0],'protected_structure_break')
        self.assertAlmostEqual(trades.exit_price.iloc[0],10.)

    def test_short_execution_spread_costs(self):
        f=frame(5); f.loc[f.index[3],['open','high','low','close']]=[9.5,10.,8.,8.8]
        ctx=pd.DataFrame({'phase':['broad_channel']*5,'obstacle_short':[8.5]*5},index=f.index)
        c=config(spread=.2,slippage=.1,commission_per_unit=.05)
        trades,_,_=m.execute_managed(f,signal(f,-1),c,ctx,annotations(f))
        t=trades.iloc[0]
        self.assertEqual(t.side,-1); self.assertAlmostEqual(t.entry_price,9.8)
        self.assertAlmostEqual(t.exit_price,8.8)
        self.assertAlmostEqual(t.net_pnl,((9.8-8.8)-.1)*t.units)

    def test_execution_prefix_and_future_perturbation(self):
        f=frame(7); a=annotations(f,{3:[event(3,9,'protected_structure_break',-1,source_event_ids=(8,))]})
        q=signal(f); full,full_s,_=m.execute_managed(f,q,config(),structure=a)
        for n in range(2,len(f)+1):
            trades,signals,_=m.execute_managed(f.iloc[:n],q,config(),structure=a.iloc[:n])
            expected=full[full.exit_bar<n].reset_index(drop=True)
            if trades.empty:
                self.assertTrue(expected.empty)
                self.assertEqual(trades.columns.tolist(),expected.columns.tolist())
            else:
                pd.testing.assert_frame_equal(trades,expected)
            pd.testing.assert_frame_equal(signals,full_s)
        changed=f.copy(); changed.loc[f.index[5]:,['open','high','low','close']]=[70.,80.,60.,75.]
        trades,_,_=m.execute_managed(changed,q,config(),structure=a)
        pd.testing.assert_frame_equal(trades,full)

    def test_range_bounds_adapter_and_phase_restore(self):
        f=frame(5); f.loc[f.index[3],['open','high','low','close']]=[10.5,12.,10.,11.]
        ctx=pd.DataFrame({'background':['range','range','narrow_channel','narrow_channel','narrow_channel'],
            'evidence':[{'range_bounds':(9.,11.5)} for _ in range(5)]},index=f.index)
        trades,_,summary=m.execute_managed(f,signal(f),config(),ctx,annotations(f))
        self.assertTrue(trades.empty); self.assertIsNotNone(summary['open_position'])
        p=m.build_management_plan(f,ctx,annotations(f))
        self.assertEqual(p.long_target.iloc[0],11.5)
        self.assertIsNone(p.instructions.iloc[2][1]['target'])

    def test_phase_obstacle_already_crossed_exits_next_open(self):
        f=frame(5); f.loc[f.index[2],['open','high','low','close']]=[10.5,12.,10.,11.8]
        ctx=pd.DataFrame({'phase':['narrow_channel','narrow_channel','range','range','range'],
                          'obstacle_long':[11.5]*5},index=f.index)
        trades,_,_=m.execute_managed(f,signal(f),config(),ctx,annotations(f))
        self.assertEqual(trades.exit_bar.iloc[0],3)
        self.assertAlmostEqual(trades.exit_price.iloc[0],10.)

    def test_expiry_structural_cancel_and_end_close(self):
        f=frame(5); q=signal(f); q['entry']=15.; q['expiry_bar']=1
        _,s,summary=m.execute_managed(f,q,replace(config(),mode='fixed'))
        self.assertEqual(s.status.iloc[0],'expired'); self.assertIsNone(summary['pending_order'])
        q=signal(f); q['entry']=15.; q['stop']=9.8
        _,s,_=m.execute_managed(f,q,replace(config(),mode='fixed'))
        self.assertEqual(s.status_reason.iloc[0],'EX.STRUCTURE_INVALIDATED')
        trades,_,_=m.execute_managed(f,signal(f),replace(config(),mode='fixed'),close_at_end=True)
        self.assertEqual(trades.exit_reason.iloc[0],'end_of_data')


if __name__=='__main__':
    unittest.main(verbosity=2)
