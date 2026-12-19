"""Independent regression suite. Run this file with bundled Python, never pytest.
No parent package imports, settings, market data, network or live services.
"""
import ast
import importlib.util
import pathlib
import sys
import unittest
from dataclasses import replace
sys.dont_write_bytecode = True
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACKAGE = ROOT / 'pa_engine' / 'price_action'
SPEC = importlib.util.spec_from_file_location('review_price_action', PACKAGE / '__init__.py', submodule_search_locations=[str(PACKAGE)])
pa = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pa
SPEC.loader.exec_module(pa)
from review_price_action.execution import execute
from review_price_action.strategy import generate
from review_price_action.types import SIGNAL_COLUMNS


def bars(rows, index=None):
    return pd.DataFrame(rows, columns=['open','high','low','close'], index=pd.date_range('2025-01-01', periods=len(rows), freq='h') if index is None else index, dtype=float)


def signals(frame, specs=None):
    specs = [{}] if specs is None else specs
    result = []
    for k, changes in enumerate(specs):
        q = dict(signal_id=k, bar=0, time=frame.index[0], setup='second_entry', side=1, entry=101., stop=99., target=105., expiry_bar=4, background='narrow_channel', evidence={}, rule_ids=('TEST',), status='pending', status_reason='', fill_bar=None, initial_risk=2.)
        q.update(changes)
        q['time'] = frame.index[q['bar']]
        result.append(q)
    return pd.DataFrame(result, columns=SIGNAL_COLUMNS)


def config(**kwargs):
    return pa.PAConfig(execution=pa.ExecutionConfig(risk_cash=100., **kwargs))


def simulate(rows, specs=None, cfg=None, end=False, index=None):
    f = bars(rows, index)
    cfg = config() if cfg is None else cfg
    return execute(pa.build_features(f, cfg.features), signals(f, specs), cfg, end)


def machine(rows, **overrides):
    """Synthetic closed-bar features isolate state/setup branches from indicators."""
    f = bars(rows)
    defaults = dict(atr=1., ema=100., ema_slope=.2, body=.8, close_position=.9, efficiency=.8, overlap_mean=.2, previous_high=110., previous_low=90., ready=True)
    defaults.update(overrides)
    for name, value in defaults.items():
        f[name] = value
    return f


def canonical(frame):
    # DataFrame inference may represent absent breakout metadata as None or NaN.
    return frame.astype(object).where(frame.notna(), None)


def se_fixture():
    return machine([(100,100.3,99.8,100.1), (100,100.2,99.4,99.5), (99.5,100.5,99.4,100.4), (100.4,100.5,99.7,99.8), (99.8,100.8,99.7,100.7), (100.7,101,100.5,100.8)])


class ExecutionTests(unittest.TestCase):
    def test_signal_bar_cannot_fill(self):
        tr, ss, sm = simulate([(100,110,90,100),(100,100.5,99.5,100)])
        self.assertTrue(tr.empty)
        self.assertIsNone(sm['open_position'])
        self.assertEqual(ss.iloc[0].status, 'pending')

    def test_next_bar_fill_and_fill_bar_stop(self):
        tr, ss, _ = simulate([(100,100.5,99.5,100),(100,106,98,101)])
        self.assertEqual(len(tr), 1)
        self.assertEqual((tr.iloc[0].entry_bar,tr.iloc[0].exit_bar), (1,1))
        self.assertEqual(tr.iloc[0].exit_reason, 'fill_bar_stop')
        self.assertAlmostEqual(tr.iloc[0].net_pnl, -100)
        self.assertEqual(ss.iloc[0].fill_bar, 1)

    def test_fill_bar_target_is_deferred(self):
        tr, _, sm = simulate([(100,100.5,99.5,100),(100,106,99.5,104)])
        self.assertTrue(tr.empty)
        self.assertIsNotNone(sm['open_position'])

    def test_existing_position_stop_before_target_both_sides(self):
        for side in (1,-1):
            rows = [(100,100.5,99.5,100),(100,101.5,99.5,101),(101,106,98,100)] if side==1 else [(100,100.5,99.5,100),(100,100.5,98.5,99),(99,102,94,100)]
            spec = {} if side==1 else dict(side=-1,entry=99.,stop=101.,target=95.)
            with self.subTest(side=side):
                tr,_,_ = simulate(rows,[spec])
                self.assertEqual(tr.iloc[0].exit_reason,'stop')
                self.assertAlmostEqual(tr.iloc[0].r_multiple,-1)

    def test_gap_entry_keeps_initial_size_and_can_lose_beyond_one_r(self):
        for side in (1,-1):
            rows = [(100,100.5,99.5,100),(102,103,101.5,102)] if side==1 else [(100,100.5,99.5,100),(98,98.5,97,98)]
            spec = {} if side==1 else dict(side=-1,entry=99.,stop=101.,target=95.)
            tr,ss,sm = simulate(rows,[spec],end=True)
            self.assertEqual(ss.iloc[0].status,'filled')
            self.assertEqual(tr.iloc[0].units,50.)
            self.assertEqual(tr.iloc[0].planned_risk_cash,100.)
            self.assertEqual(tr.iloc[0].initial_risk,2.)
            stoprows=rows+([(102,103,98,100)] if side==1 else [(98,102,97,100)])
            stopped,_,_=simulate(stoprows,[spec])
            self.assertAlmostEqual(stopped.iloc[0].r_multiple,-1.5)
            rejected,reasons,_=simulate(rows,[spec],config(fill_risk_policy='research_strict'))
            self.assertTrue(rejected.empty)
            self.assertEqual(reasons.iloc[0].status_reason,'EX.FILL_RISK_OR_TARGET')

    def test_spread_increase_at_trigger_keeps_resting_order(self):
        f=pa.build_features(bars([(100,100.5,99.5,100),(100,101.5,99.5,101)]),pa.FeatureConfig())
        f['spread']=[.1,.3]
        tr,ss,_=execute(f,signals(f),config())
        self.assertTrue(tr.empty)
        self.assertEqual(ss.iloc[0].status,'filled')
        _,strict,_=execute(f,signals(f),config(fill_risk_policy='research_strict'))
        self.assertEqual(strict.iloc[0].status_reason,'EX.FILL_RISK_OR_TARGET')

    def test_entry_gap_beyond_target_is_filled_and_charged_conservatively(self):
        for side in (1,-1):
            rows=[(100,100.5,99.5,100),(108,109,107,108)] if side==1 else [(100,100.5,99.5,100),(92,93,91,92)]
            spec={} if side==1 else dict(side=-1,entry=99.,stop=101.,target=95.)
            tr,ss,_=simulate(rows,[spec])
            self.assertEqual(ss.iloc[0].status,'filled')
            self.assertEqual(tr.iloc[0].exit_reason,'entry_gap_beyond_target')
            self.assertAlmostEqual(tr.iloc[0].r_multiple,-1.5)

    def test_existing_stop_gap_uses_adverse_open(self):
        tr,_,_=simulate([(100,100.5,99.5,100),(100,101.5,99.5,101),(97,98,96,97)])
        self.assertEqual(tr.iloc[0].exit_reason,'stop_gap')
        self.assertEqual(tr.iloc[0].exit_price,97)
        self.assertAlmostEqual(tr.iloc[0].r_multiple,-2)

    def test_target_gap_no_windfall(self):
        tr,_,_=simulate([(100,100.5,99.5,100),(100,101.5,99.5,101),(108,109,107,108)])
        self.assertEqual(tr.iloc[0].exit_price,105)
        self.assertEqual(tr.iloc[0].exit_reason,'target')

    def test_costs_accounting_both_sides(self):
        cfg=config(spread=.2,slippage=.1,commission_per_unit=.05,point_value=10.)
        for side in (1,-1):
            rows=[(100,100.5,99.5,100),(100,101.5,99.5,101),(101,102,98,100)] if side==1 else [(100,100.5,99.5,100),(100,100.5,98.5,99),(99,102,98,100)]
            spec={} if side==1 else dict(side=-1,entry=99.,stop=101.,target=95.)
            tr,_,sm=simulate(rows,[spec],cfg)
            p=tr.iloc[0]
            expected=(side*(p.exit_price-p.entry_price)*10.-.1)*p.units
            self.assertAlmostEqual(p.net_pnl,expected)
            self.assertAlmostEqual(sm['final_equity'],10000.+expected)
            self.assertAlmostEqual(p.r_multiple,-1.)
            self.assertLessEqual(p.planned_risk_cash,100.+1e-8)

    def test_expiry_inclusive_last_bar(self):
        rows=[(100,100.5,99.5,100)]*3+[(100,101.5,99.5,101)]
        _,ss,sm=simulate(rows,[dict(expiry_bar=3)])
        self.assertEqual(ss.iloc[0].status,'filled')
        _,ss,sm=simulate(rows,[dict(expiry_bar=2)])
        self.assertEqual(ss.iloc[0].status,'expired')
        self.assertIsNone(sm['open_position'])

    def test_duplicate_orders_and_occupied_position_ignored(self):
        rows=[(100,100.5,99.5,100),(100,101.5,99.5,101),(101,102,100,101)]
        tr,ss,sm=simulate(rows,[{},dict(bar=0),dict(bar=1)])
        self.assertEqual(list(ss.status),['filled','ignored','ignored'])
        self.assertTrue(tr.empty)
        self.assertEqual(sm['open_position']['signal_id'],0)

    def test_daily_realized_lock_then_next_day_reset(self):
        rows=[(100,100.5,99.5,100),(100,101.5,98.5,100),(100,100.5,99.5,100),(100,101.5,99.5,101)]
        ix=pd.to_datetime(['2025-01-01 09:00','2025-01-01 10:00','2025-01-02 09:00','2025-01-02 10:00'])
        tr,ss,sm=simulate(rows,[{},dict(bar=1),dict(bar=2)],config(daily_loss_fraction=.005),index=ix)
        self.assertEqual(len(tr),1)
        self.assertEqual(ss.iloc[1].status_reason,'EX.DAILY_LOSS')
        self.assertEqual(ss.iloc[2].status,'filled')

    def test_marked_daily_loss_exits_next_bar(self):
        rows=[(100,100.5,99.5,100),(100,101.5,99.5,100),(100.2,100.7,99.7,100.4)]
        tr,ss,_=simulate(rows,[{}],config(daily_loss_fraction=.004))
        self.assertEqual(len(tr),1)
        self.assertEqual(tr.iloc[0].exit_reason,'daily_loss')
        self.assertEqual(tr.iloc[0].exit_bar,2)

    def test_max_holding_and_end_opt_in(self):
        rows=[(100,100.5,99.5,100),(100,101.5,99.5,101),(101,102,100,101)]
        tr,_,sm=simulate(rows)
        self.assertTrue(tr.empty)
        self.assertIsNotNone(sm['open_position'])
        tr,_,_=simulate(rows,end=True)
        self.assertEqual(tr.iloc[0].exit_reason,'end_of_data')
        tr,_,_=simulate(rows,cfg=config(max_holding_bars=1))
        self.assertEqual(tr.iloc[0].exit_reason,'max_holding')

    def test_pending_order_cancels_after_structural_stop_breach(self):
        # Structural invalidation is observed at bar close before a later fill.
        # Bar 1 breaks the long setup stop without touching entry, bar 2 recovers.
        tr,ss,sm=simulate([(100,100.5,99.5,100),(100,100.5,98.,99.),(100,101.5,99.5,101.)])
        self.assertEqual(ss.iloc[0].status,'cancelled')
        self.assertIsNone(sm['open_position'])
        self.assertTrue(tr.empty)



    def test_pending_space_recheck_uses_latest_known_obstacle(self):
        rows=[(100,100.5,99.5,100),(100,100.8,99.8,100.2)]
        f=bars(rows);cfg=config(spread=0.,slippage=0.)
        sig=signals(f,[dict(entry=101.,stop=99.,target=110.,expiry_bar=3,evidence={'pending_space_check':{'min_average_bar_space':1.,'average_bar_period':2}})])
        plan=pd.DataFrame([dict(available_bar=i,effective_bar=i+1,instructions={1:{'target':101.5}}) for i in range(len(f))],index=f.index)
        tr,ss,sm=execute(pa.build_features(f,cfg.features),sig,cfg,management_plan=plan)
        self.assertTrue(tr.empty)
        self.assertEqual(ss.iloc[0].status,'cancelled')
        self.assertEqual(ss.iloc[0].status_reason,'EX.PREMISE_SPACE_FAILED')
    def test_pending_space_sufficient_keeps_order_pending(self):
        rows=[(100,100.5,99.5,100),(100,100.8,99.8,100.2)]
        f=bars(rows);cfg=config(spread=0.,slippage=0.)
        sig=signals(f,[dict(entry=101.,stop=99.,target=110.,expiry_bar=3,evidence={'pending_space_check':{'min_average_bar_space':1.,'average_bar_period':2}})])
        plan=pd.DataFrame([dict(available_bar=i,effective_bar=i+1,instructions={1:{'target':102.5}}) for i in range(len(f))],index=f.index)
        tr,ss,sm=execute(pa.build_features(f,cfg.features),sig,cfg,management_plan=plan)
        self.assertTrue(tr.empty)
        self.assertEqual(ss.iloc[0].status,'pending')
    def test_pending_premise_break_cancels_without_waiting_expiry(self):
        # A retest pending order whose saved breakout level is closed through
        # must cancel at that close, even though the original structural stop is intact.
        rows=[(100,100.5,99.5,100),(100,100.5,99.5,100),(99,99.4,98.2,98.4)]
        tr,ss,sm=simulate(rows,[dict(evidence={'premise_break_level':100.,'entry_kind':'retest_stop'},expiry_bar=4)])
        self.assertEqual(ss.iloc[0].status,'cancelled')
        self.assertEqual(ss.iloc[0].status_reason,'EX.PREMISE_BREAK_LEVEL_FAILED')
        self.assertTrue(tr.empty)
    def test_legacy_pending_without_premise_keeps_old_behaviour(self):
        rows=[(100,100.5,99.5,100),(100,100.5,99.5,100),(99.5,99.6,99.2,99.3)]
        tr,ss,_=simulate(rows,[dict(expiry_bar=4)])
        self.assertEqual(ss.iloc[0].status,'pending')

    def test_short_pending_structural_invalidation_and_bid_domain(self):
        rows=[(100,100.5,99.5,100),(100,102,99.5,101.5),(100,100.5,98.5,99)]
        tr,ss,sm=simulate(rows,[dict(side=-1,entry=99.,stop=101.,target=95.)],config(spread=.2))
        self.assertEqual(ss.iloc[0].status_reason,'EX.STRUCTURE_INVALIDATED')
        self.assertTrue(tr.empty)
        self.assertIsNone(sm['open_position'])

    def test_opposite_strong_exit_acts_next_bar(self):
        cfg=config(exit_on_opposite_strong=True)
        f=machine([(100,100.5,99.5,100),(100,101.5,99.5,101),(102,102.1,100.5,100.6),(100.7,101,100,100.5)],close_position=[.5,.9,.05,.5])
        tr,_,_=execute(f,signals(f),cfg)
        self.assertEqual(tr.iloc[0].exit_reason,'opposite_strong')
        self.assertEqual(tr.iloc[0].exit_bar,3)
        self.assertEqual(tr.iloc[0].exit_price,100.7)

    def test_trailing_stop_only_applies_following_bar(self):
        f=machine([(100,100.5,99.5,100),(100,101.5,99.5,101),(101,102.5,100.8,102),(101,102,100.5,101)])
        tr,_,_=execute(f,signals(f),config(trail_structure=True))
        self.assertEqual(tr.iloc[0].exit_bar,3)
        self.assertAlmostEqual(tr.iloc[0].exit_price,100.7)
        self.assertEqual(tr.iloc[0].stop,99.)

    def test_execution_prefix_suffix_with_filled_trade(self):
        rows=[(100,100.5,99.5,100),(100,101.5,99.5,101),(101,106,100,105),(105,106,104,105)]
        f=pa.build_features(bars(rows),pa.FeatureConfig());sig=signals(f)
        full=execute(f,sig,config())
        self.assertEqual(len(full[0]),1)
        for n in (1,2,3):
            p=execute(f.iloc[:n],sig,config())
            pd.testing.assert_frame_equal(p[0],full[0][full[0].exit_bar<n].reset_index(drop=True),check_dtype=False)
            altered=f.copy();altered.loc[altered.index[n]:,['open','high','low','close']]=[1000.,1100.,1.,1050.]
            q=execute(altered,sig,config())
            pd.testing.assert_frame_equal(full[0][full[0].exit_bar<n].reset_index(drop=True),q[0][q[0].exit_bar<n].reset_index(drop=True),check_dtype=False)

    def test_cost_reward_and_min_size_rejection(self):
        rows=[(100,100.5,99.5,100)]*2
        for cfg,reason in [(config(spread=3.),'EX.COST_REWARD_RISK'),(config(min_units=100.,max_units=100.),'EX.MIN_SIZE')]:
            _,ss,_=simulate(rows,cfg=cfg)
            self.assertEqual(ss.iloc[0].status_reason,reason)


class StrategyTests(unittest.TestCase):
    def test_background_confirmation_and_direction_reversal(self):
        f=machine([(100,100.5,99.5,100.1)]*6,ema_slope=[.2,.2,-.2,-.2,0.,0.],efficiency=[.8,.8,.8,.8,.1,.1],overlap_mean=[.2,.2,.2,.2,.8,.8])
        _,s,_=generate(f,pa.StrategyConfig())
        self.assertEqual(list(s.background),['transition','narrow_channel','narrow_channel','narrow_channel','narrow_channel','range'])
        self.assertEqual(list(s.direction),[0,1,1,-1,-1,0])

    def test_broad_channel_and_transition_confirmation(self):
        f=machine([(100,100.5,99.5,100.1)]*4,efficiency=[.4,.4,.1,.1],overlap_mean=.2,ema_slope=[.2,.2,0.,0.])
        _,s,_=generate(f,pa.StrategyConfig())
        self.assertEqual(list(s.background),['transition','broad_channel','broad_channel','transition'])

    def test_second_entry_requires_ordered_opposite_leg(self):
        f=se_fixture()
        c=pa.StrategyConfig(state_confirm_bars=1,enabled_setups=('second_entry',))
        sig,_,j=generate(f,c)
        self.assertEqual(len(sig),1)
        e=sig.iloc[0].evidence
        self.assertEqual([e[k] for k in ('pullback_bar','first_attempt_bar','opposite_leg_bar','second_attempt_bar')],[1,2,3,4])
        self.assertEqual(list(j.event),['armed','first','opposite','signal'])
        for n in (2,3,4):
            self.assertTrue(generate(f.iloc[:n],c)[0].empty)
        changed=f.copy()
        changed.loc[changed.index[3],['open','close']]=[99.7,100.4]
        self.assertTrue(generate(changed,c)[0].empty)

    def test_second_entry_expiry_and_invalidation(self):
        c=pa.StrategyConfig(state_confirm_bars=1,enabled_setups=('second_entry',),setup_expiry_bars=1)
        sig,_,j=generate(se_fixture(),c)
        self.assertTrue(sig.empty)
        self.assertIn('expired',list(j.event))
        f=se_fixture(); f.loc[f.index[2],'close']=89.
        sig,_,j=generate(f,replace(c,setup_expiry_bars=12))
        self.assertTrue(sig.empty)
        self.assertIn('invalidated',list(j.event))

    def test_break_follow_test_strict_chronology(self):
        f=machine([(99,99.5,98.5,99),(99,101.1,98.9,101),(101,102.1,100.9,102),(100,101.1,99.9,101)],previous_high=100.,previous_low=90.)
        c=pa.StrategyConfig(enabled_setups=('breakout_pullback',))
        sig,s,j=generate(f,c)
        self.assertEqual(len(sig),1)
        self.assertEqual(sig.iloc[0].evidence['breakout_bar'],1)
        self.assertEqual(sig.iloc[0].evidence['follow_bar'],2)
        self.assertEqual(sig.iloc[0].evidence['test_bar'],3)
        self.assertEqual(s.iloc[1].background,'breakout')
        for n in (2,3):
            self.assertTrue(generate(f.iloc[:n],c)[0].empty)



    def test_breakout_pullback_is_retest_stop_with_structure_target(self):
        f=machine([(99,99.5,98.5,99),(99,101.1,98.9,101),(101,102.1,100.9,102),(100,101.1,99.9,101)],previous_high=100.,previous_low=90.)
        sig,_,_=generate(f,pa.StrategyConfig(enabled_setups=('breakout_pullback',)))
        self.assertEqual(len(sig),1)
        e=sig.iloc[0].evidence
        self.assertEqual(e['entry_kind'],'retest_stop')
        self.assertEqual(e['target_basis'],'structure_R')
        self.assertGreater(e['measured_move_reference'],sig.iloc[0].entry)
        self.assertNotEqual(sig.iloc[0].target,e['measured_move_reference'])
    def test_second_entry_is_pullback_stop_with_structure_target(self):
        f=se_fixture()
        sig,_,_=generate(f,pa.StrategyConfig(state_confirm_bars=1,enabled_setups=('second_entry',)))
        self.assertEqual(len(sig),1)
        e=sig.iloc[0].evidence
        self.assertEqual((e['entry_kind'],e['target_basis']),('pullback_stop','structure_R'))

    def test_range_failed_break_and_midpoint(self):
        f=machine([(100,100.5,99.5,100),(89.8,91.1,89.5,91)],previous_high=110.,previous_low=90.,efficiency=.1,overlap_mean=.8,ema_slope=0.)
        sig,_,_=generate(f,pa.StrategyConfig(enabled_setups=('range_rejection',),state_confirm_bars=1))
        self.assertEqual(len(sig),1)
        self.assertEqual(sig.iloc[0].side,1)
        self.assertEqual(sig.iloc[0].target,100.)

    def test_same_bar_setup_priority_is_fixed_membership_only(self):
        # One bullish breakout, follow, pullback and second entry share bar 4.
        f=se_fixture().iloc[:5].copy()
        f['previous_high']=[100.,99.,100.,100.,100.]
        f.loc[f.index[1],['open','close','body','close_position']]=[100.,99.5,.8,.9]
        # Seed breakout at0, advance follow at2, retest at4 with second attempt.
        f.loc[f.index[0],['open','close','high']]=[99.,100.1,100.3]
        f.loc[f.index[0],'previous_high']=99.5
        c=pa.StrategyConfig(state_confirm_bars=1,enabled_setups=('second_entry','breakout_pullback'))
        a=generate(f,c)[0]
        b=generate(f,replace(c,enabled_setups=tuple(reversed(c.enabled_setups))))[0]
        pd.testing.assert_frame_equal(a,b)
        collision=a[a.bar==4]
        self.assertEqual(list(collision.setup),['breakout_pullback','second_entry'])
        tr,ss,_=execute(f,a,config())
        self.assertEqual(list(ss[ss.bar==4].status),['pending','ignored'])

    def test_all_setups_disabled(self):
        self.assertTrue(generate(se_fixture(),pa.StrategyConfig(enabled_setups=()))[0].empty)

    def test_generate_prefix_suffix_nonempty_signals(self):
        f=se_fixture();c=pa.StrategyConfig(state_confirm_bars=1)
        full=generate(f,c)
        self.assertGreater(len(full[0]),0)
        for n in range(2,len(f)+1):
            prefix=generate(f.iloc[:n],c)
            for k,col in ((0,'bar'),(1,'bar'),(2,'bar')):
                pd.testing.assert_frame_equal(prefix[k].reset_index(drop=True),full[k][full[k][col]<n].reset_index(drop=True),check_dtype=False)
        changed=f.copy();changed.loc[changed.index[5],['open','high','low','close']]=[1000.,1100.,1.,1050.]
        alt=generate(changed,c)
        for a,b in zip(full,alt):
            pd.testing.assert_frame_equal(canonical(a[a.bar<5].reset_index(drop=True)),canonical(b[b.bar<5].reset_index(drop=True)),check_dtype=False)


class CausalityAndInputTests(unittest.TestCase):
    def test_raw_ohlc_prefix_and_suffix_features_states_signals_trades(self):
        # Repeated deterministic edge failures produce actual range rejection orders.
        rows=[]
        for k in range(80):
            rows.append((100.,101.,99.,100.+(.15 if k%2 else -.15)))
        rows.extend([(98.8,99.5,98.5,99.45),(99.5,100.5,99.4,100.2)]*12)
        f=bars(rows)
        cfg=pa.PAConfig(strategy=pa.StrategyConfig(range_edge_fraction=.49,range_overlap=.4,range_target='opposite'))
        full=pa.run(f,cfg)
        self.assertGreater(len(full.signals),0,'fixture must exercise decisions')
        for n in (30,80,82,95):
            p=pa.run(f.iloc[:n],cfg)
            pd.testing.assert_frame_equal(p.features,full.features.iloc[:n])
            for name in ('states','journal','signals','trades'):
                a=getattr(p,name);b=getattr(full,name)
                key='exit_bar' if name=='trades' else 'bar'
                b=b[b[key]<n].reset_index(drop=True)
                if name=='signals':
                    a=a.drop(columns=['status','status_reason','fill_bar']);b=b.drop(columns=['status','status_reason','fill_bar'])
                pd.testing.assert_frame_equal(a.reset_index(drop=True),b,check_dtype=False)
            altered=f.copy();altered.iloc[n:]=altered.iloc[n:]*3.
            q=pa.run(altered,cfg)
            pd.testing.assert_frame_equal(full.features.iloc[:n],q.features.iloc[:n])
            pd.testing.assert_frame_equal(canonical(full.states.iloc[:n]),canonical(q.states.iloc[:n]),check_dtype=False)
            for name in ('signals','journal','trades'):
                a=getattr(full,name);b=getattr(q,name)
                key='exit_bar' if name=='trades' else 'bar'
                a=a[a[key]<n].reset_index(drop=True);b=b[b[key]<n].reset_index(drop=True)
                if name=='signals':
                    a=a.drop(columns=['status','status_reason','fill_bar']);b=b.drop(columns=['status','status_reason','fill_bar'])
                pd.testing.assert_frame_equal(canonical(a),canonical(b),check_dtype=False)

    def test_invalid_input_rejected_and_input_unchanged(self):
        f=bars([(100,101,99,100)]*3);before=f.copy(deep=True)
        pa.run(f)
        pd.testing.assert_frame_equal(f,before)
        for bad in (f.iloc[::-1],pd.concat([f.iloc[:1],f.iloc[:1]]),f.assign(high=98.),f.assign(spread=-.1),f.assign(close=float('nan'))):
            with self.subTest(kind=str(bad.index)):
                with self.assertRaises(ValueError):pa.run(bad)

    def test_strategy_numeric_string_rejected_at_configuration(self):
        with self.assertRaises(ValueError):
            pa.StrategyConfig(breakout_atr='0.1')

    def test_strategy_invalid_numeric_type_has_clear_value_error(self):
        with self.assertRaises(ValueError):
            pa.StrategyConfig(strong_body='0.6')

    def test_core_imports_are_research_only(self):
        allowed={'math','dataclasses','numpy','pandas','copy','collections'}
        for path in PACKAGE.glob('*.py'):
            if path.name.startswith('selftest'):continue
            tree=ast.parse(path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):
                    for alias in node.names:self.assertIn(alias.name.split('.')[0],allowed)
                if isinstance(node,ast.ImportFrom) and node.level==0:
                    self.assertIn(node.module.split('.')[0],allowed)


if __name__ == '__main__':
    unittest.main(verbosity=2)