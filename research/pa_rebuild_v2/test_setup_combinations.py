"""Standalone setup-combination scope regression tests."""
import sys,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from run_setup_combinations import configure,NAMES
from pa_engine.config import load_params

class SetupTests(unittest.TestCase):
    def test_all_31_nonempty_subsets_are_unique(self):
        combos=[tuple(n for j,n in enumerate(NAMES) if m&(1<<j)) for m in range(1,32)]
        self.assertEqual(len(NAMES),5)
        self.assertEqual(len(set(combos)),31)
        self.assertEqual(combos[-1],NAMES)
    def test_only_enabled_switches_change(self):
        original=load_params(HERE.parents[1]/'config/engine/params/v064.json').model_dump()
        for mask in range(1,32):
            chosen=[n for j,n in enumerate(NAMES) if mask&(1<<j)]
            current=configure(chosen).model_dump()
            for name in NAMES:
                self.assertEqual(current['setups'][name]['enabled'],name in chosen)
                current['setups'][name]['enabled']=original['setups'][name]['enabled']
            self.assertEqual(current,original)
    def test_config_objects_are_independent(self):
        a=configure(NAMES);b=configure(('range_fade','failed_breakout'))
        a.setups.trend_pullback.regimes.append('range')
        self.assertNotIn('range',b.setups.trend_pullback.regimes)

if __name__=='__main__':unittest.main(verbosity=2)
