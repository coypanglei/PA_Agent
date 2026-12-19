"""Reproducible legacy v064 baseline, no LLM calls or registry writes."""
import sys, json, argparse, traceback
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT.parent / '_pydeps')]
import pandas as pd
from pa_engine.config import load_params, with_overrides
from pa_engine.backtest.api import DataSet, backtest
from pa_engine.llm.bundle import build_llm
OUT = Path(__file__).resolve().parent
class NoCache:
    def __getattr__(self, name):
        raise AssertionError('LLM cache must not be accessed: ' + name)
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--m1', action='store_true')
    parser.add_argument('--lag-atr', action='store_true')
    args = parser.parse_args()
    label = ('legacy_m1_reference' if args.m1 else 'legacy_m15_baseline') + ('_lag_atr' if args.lag_atr else '')
    if args.lag_atr:
        import pa_engine.exec.rules as rules
        original = rules.ratchet_sl_scaled
        def previous_atr(pos, ex, f, i):
            return original(pos, ex, f, max(i-1,0))
        rules.ratchet_sl_scaled = previous_atr
    try:
        p = with_overrides(load_params('v064'), {'llm.context':'off','llm.veto':'off','llm.tp1':'off'})
        bundle = build_llm(p, cache=NoCache())
        assert bundle.tp1_hook is None
        ds = DataSet.load(p.symbol, use_m1=args.m1, timeframe=p.timeframe)
        r = backtest(ds,p,'2009-01-01..2026-12-11',save=False,filters=bundle.filters)[0]
        r.trades.to_csv(OUT / (label + '_trades.csv'), index=False)
        if len(r.trades):
            t = r.trades.copy()
            t['year'] = pd.to_datetime(t.exit_ts, unit='ms', utc=True).dt.year
            t['split'] = t['year'].map(lambda y: 'train' if y <= 2020 else ('validation' if y <= 2023 else 'test'))
            t.groupby(['split','year','setup']).r.agg(['count','sum','mean']).to_csv(OUT / (label + '_year_setup.csv'))
            t.groupby('split').r.agg(['count','sum','mean']).to_csv(OUT / (label + '_splits.csv'))
        from validate_strategy import weekly_bootstrap
        t = r.trades.rename(columns={'exit_ts':'exit_time','r':'r_multiple'}).copy()
        t['exit_time'] = pd.to_datetime(t['exit_time'],unit='ms',utc=True)
        weekly = {}
        for n,a,b in [('full','2009-03-15','2026-12-11'),('train','2009-03-15','2021-01-01'),('validation','2021-01-01','2024-01-01'),('test','2024-01-01','2026-12-11')]:
            weekly[n] = weekly_bootstrap(t,a,b)
        (OUT / (label + '_weekly.json')).write_text(json.dumps(weekly,indent=2),encoding='utf-8')
        summary = {'label':label,'params_version':p.version,'params_hash':p.sha(),'llm':'all off','filters':[type(f).__name__ for f in bundle.filters], 'period':'2009-01-01..2026-12-11', 'bars':r.bars,'trades':len(r.trades),'sum_r':float(r.trades.r.sum()),'mean_r':float(r.trades.r.mean()) if len(r.trades) else None,'m1_coverage':r.m1_coverage,'seconds':r.seconds,'caution':'M15 and M1 raw scaled ratchet may read current incomplete M15 ATR. Lag-ATR changes only that access; other current-bar uses remain unaudited. Backtest/live trails differ; execution differs from new engine.'}
        (OUT / (label + '.json')).write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')
        print(json.dumps(summary,ensure_ascii=False),flush=True)
    except Exception:
        (OUT / (label + '_failure.txt')).write_text(traceback.format_exc(),encoding='utf-8')
        raise
if __name__ == '__main__': main()
