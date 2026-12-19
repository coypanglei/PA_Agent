"""Run directly as a script, without repository pytest/conftest or package parents."""
import ast
import importlib.util
import pathlib
import sys
import numpy as np
import pandas as pd

ROOT=pathlib.Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('standalone_price_action',ROOT/'__init__.py',submodule_search_locations=[str(ROOT)])
pa=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=pa
spec.loader.exec_module(pa)

def frame(n=180):
    rng=np.random.default_rng(7)
    change=rng.normal(0,.4,n)
    o=100+np.r_[0,np.cumsum(change[:-1])]
    close=o+change
    return pd.DataFrame(dict(open=o,high=np.maximum(o,close)+.1,low=np.minimum(o,close)-.1,close=close),index=pd.date_range('2025-01-01',periods=n,freq='h'))

def main():
    f=frame();result=pa.run(f)
    lifecycle=['status','status_reason','fill_bar']
    for n in (30,70,120):
        prefix=pa.run(f.iloc[:n])
        pd.testing.assert_frame_equal(prefix.features,result.features.iloc[:n])
        pd.testing.assert_frame_equal(prefix.states,result.states.iloc[:n])
        expected=result.signals[result.signals.bar<n].drop(columns=lifecycle).reset_index(drop=True)
        pd.testing.assert_frame_equal(prefix.signals.drop(columns=lifecycle).reset_index(drop=True),expected,check_dtype=False)
        pd.testing.assert_frame_equal(prefix.trades,result.trades[result.trades.exit_bar<n].reset_index(drop=True),check_dtype=False)
        pd.testing.assert_frame_equal(prefix.journal,result.journal[result.journal.bar<n].reset_index(drop=True),check_dtype=False)
    for path in ROOT.glob('*.py'):
        if path.name.startswith('selftest'): continue
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node,ast.Import):
                for alias in node.names:
                    assert alias.name.split('.')[0] in {'math','dataclasses','numpy','pandas','copy','collections'},alias.name
            if isinstance(node,ast.ImportFrom) and node.level==0:
                assert node.module.split('.')[0] in {'math','dataclasses','numpy','pandas','copy','collections'},node.module
    for bad in (dict(risk_fraction=0),dict(spread=-1),dict(max_holding_bars=1.5)):
        try: pa.ExecutionConfig(**bad)
        except ValueError: pass
        else: raise AssertionError(bad)
    assert pa.run(f.iloc[:0]).trades.empty
    from dataclasses import replace
    from standalone_price_action.execution import execute
    from standalone_price_action.types import SIGNAL_COLUMNS
    cfg=pa.PAConfig(execution=pa.ExecutionConfig(risk_cash=100,spread=.1,slippage=.01))
    base=frame(5)
    base.loc[:,'open']=100.;base.loc[:,'high']=100.5;base.loc[:,'low']=99.5;base.loc[:,'close']=100.
    feat=pa.build_features(base,cfg.features)
    sig=pd.DataFrame([dict(signal_id=0,bar=0,time=base.index[0],setup='second_entry',side=1,entry=101.,stop=99.,target=105.,expiry_bar=3,background='narrow_channel',evidence={},rule_ids=('TEST',),status='pending',status_reason='',fill_bar=None,initial_risk=2.)],columns=SIGNAL_COLUMNS)
    a=feat.copy();a.iloc[1,a.columns.get_loc('high')]=101.5
    a.iloc[2,a.columns.get_loc('high')]=106.;a.iloc[2,a.columns.get_loc('low')]=98.
    tr,ss,_=execute(a,sig,cfg)
    assert len(tr)==1 and tr.iloc[0].exit_reason=='stop' and tr.iloc[0].entry_bar==1
    assert abs(tr.iloc[0].r_multiple+1)<1e-8
    gap=a.copy();gap.iloc[1,gap.columns.get_loc('open')]=102.
    tr,ss,_=execute(gap,sig,cfg)
    assert len(tr)==1 and ss.iloc[0].status=='filled' and tr.iloc[0].r_multiple < -1
    strict=replace(cfg,execution=replace(cfg.execution,fill_risk_policy='research_strict'))
    tr,ss,_=execute(gap,sig,strict)
    assert tr.empty and ss.iloc[0].status=='rejected'
    tr,ss,_=execute(feat,sig,cfg)
    assert tr.empty and ss.iloc[0].status=='expired'
    # The final eligible bar can fill, or expire at close before replacement.
    first=sig.copy();first.loc[0,'expiry_bar']=1
    replacement=sig.copy();replacement.loc[0,['signal_id','bar','time','expiry_bar']]=[1,1,base.index[1],2]
    pair=pd.concat([first,replacement],ignore_index=True)
    rolling=feat.copy();rolling.iloc[2,rolling.columns.get_loc('high')]=101.5
    tr,ss,summ=execute(rolling,pair,cfg)
    assert ss.iloc[0].status=='expired' and ss.iloc[1].status=='filled' and ss.iloc[1].fill_bar==2
    tr,ss,summ=execute(feat.iloc[:2],pair,cfg)
    assert ss.iloc[0].status=='expired' and ss.iloc[1].status=='pending' and summ['pending_order']['signal_id']==1
    eligible=feat.iloc[:2].copy();eligible.iloc[1,eligible.columns.get_loc('high')]=101.5
    tr,ss,summ=execute(eligible,first,cfg)
    assert ss.iloc[0].status=='filled' and summ['open_position'] is not None
    short=sig.copy();short.loc[0,['side','entry','stop','target']]=[-1,99.,101.,95.]
    a=feat.copy();a.iloc[1,a.columns.get_loc('low')]=98.5
    a.iloc[2,a.columns.get_loc('high')]=102.;a.iloc[2,a.columns.get_loc('low')]=94.
    tr,ss,_=execute(a,short,cfg)
    assert len(tr)==1 and tr.iloc[0].exit_reason=='stop'
    assert abs(tr.iloc[0].r_multiple+1)<1e-8
    held=feat.copy();held.iloc[1,held.columns.get_loc('high')]=101.5
    tr,ss,summ=execute(held,sig,cfg)
    assert tr.empty and summ['open_position'] is not None
    tr,ss,summ=execute(held,sig,cfg,True)
    assert len(tr)==1 and tr.iloc[0].exit_reason=='end_of_data'
    print('PASS next-bar fills, stop-before-target, long/short cost symmetry, initial R, gap fill above 1R and optional strict rejection, expiry, end-of-data opt-in')
    print('PASS prefix features/states/signals/trades/journal, forbidden imports, parameter validation, empty input')
    print('signals',len(result.signals),'trades',len(result.trades),'journal',len(result.journal))

if __name__=='__main__': main()
