import unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import pandas as pd
from validate_strategy import weekly_bootstrap
class ValidationTests(unittest.TestCase):
    def test_bootstrap_includes_empty_weeks(self):
        trades=pd.DataFrame({'exit_time':['2024-01-02T00:00:00Z'],'r_multiple':[2.]})
        b=weekly_bootstrap(trades,'2024-01-01','2024-01-22',repetitions=50)
        self.assertEqual(b['weeks'],3)
        self.assertEqual(b['zero_trade_or_net_zero_weeks'],2)
        self.assertAlmostEqual(b['mean_r_per_week'],2/3)
    def test_empty(self):
        t=pd.DataFrame(columns=['exit_time','r_multiple'])
        self.assertEqual(weekly_bootstrap(t,'2024-01-01','2024-01-15',repetitions=5)['ci95'],[0,0])
if __name__=='__main__': unittest.main()
