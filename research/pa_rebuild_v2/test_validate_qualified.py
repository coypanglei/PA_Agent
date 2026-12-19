"""Research harness tests with no settings, installation or live I/O."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import unittest
import tempfile
import numpy as np
import pandas as pd
import validate_qualified as v

class ValidationTests(unittest.TestCase):
    def test_nested_nan_exactness(self):
        v.assert_nested_exact({"x":float("nan")},{"x":float("nan")})
        with self.assertRaises(AssertionError):v.assert_nested_exact({"x":1.},{"x":1.00000000001})
        with self.assertRaises(AssertionError):v.assert_nested_exact({"x":1.},{"x":np.float64(1.)})
    def test_frozen_defaults_and_sizing(self):
        o=v.OpportunityConfig()
        self.assertEqual((o.min_net_reward_risk,o.min_average_bar_space,o.average_bar_period),(.5,1.,20))
        a=v.config_for({"tick_size":.01},.03)
        b=v.config_for({"tick_size":.01},.03,2,True)
        self.assertEqual((a.pa_config.execution.initial_equity,a.pa_config.execution.risk_cash),(1e9,100.))
        self.assertEqual((b.pa_config.execution.initial_equity,b.pa_config.execution.risk_cash,b.pa_config.execution.risk_fraction),(10000.,None,.01))
        self.assertEqual(b.pa_config.execution.slippage,.06)
    def test_closed_equity_initial_peak_and_boundary(self):
        t=pd.DataFrame(dict(exit_time=["2024-01-01T00:00Z","2024-01-02T00:00Z","2024-01-03T00:00Z"],r_multiple=[-1.,2.,-3.],net_pnl=[-100.,200.,-300.]))
        s=v.statistics(t,v.utc("2024-01-01"),v.utc("2024-01-03"),10000.)
        self.assertEqual((s["trades"],s["sum_r"],s["ending_closed_equity"]),(2,1.,10100.))
        self.assertEqual(s["closed_trade_max_drawdown_r"],-1.)
        self.assertEqual(s["closed_equity_max_drawdown"],-100.)
        self.assertAlmostEqual(s["closed_equity_max_drawdown_fraction"],-.01)
    def test_empty_statistics(self):
        t=pd.DataFrame(columns=["exit_time","r_multiple","net_pnl"])
        s=v.statistics(t,v.utc("2024-01-01"),v.utc("2025-01-01"),10000.)
        self.assertEqual(s["trades"],0)
        self.assertIsNone(s["profit_factor"])
        self.assertEqual(s["closed_equity_max_drawdown_fraction"],0.)
    def test_split_coverage(self):
        f=pd.DataFrame(index=pd.date_range("2020-12-31T23:45Z",periods=3,freq="15min"))
        r=v.ranges(f)
        self.assertEqual(r["train"][1],v.utc("2021-01-01"))
        self.assertEqual(r["validation"][0],v.utc("2021-01-01"))
        self.assertNotIn("test",r)
    def test_paired_zero_weeks_and_conservation(self):
        t=pd.DataFrame(dict(exit_time=["2024-01-08T00:00Z"],r_multiple=[2.]))
        a=v.paired.aggregate(t,v.utc("2024-01-01"),v.utc("2024-01-29"))
        self.assertEqual(a.r.tolist(),[0.,2.,0.,0.])
        self.assertEqual(v.paired.paired_difference(a.r,a.r).sum(),0.)
        b=v.paired.bootstrap(np.zeros(4),8,repetitions=50)
        self.assertEqual(b["sum_ci95"],[0.,0.])
    def test_real_data_load_and_frozen_slippage(self):
        f,s,slip,a=v.load_data()
        self.assertEqual(len(f),421701)
        self.assertEqual((s["point"],s["tick_size"]),(.01,.01))
        self.assertAlmostEqual(slip,.029318859692205983,places=16)
        self.assertTrue((f.spread>=.2).all())
        self.assertEqual(a["missing_spread"]+a["zero_spread"],420598)

if __name__=="__main__":unittest.main()
