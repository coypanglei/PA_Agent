import sys,unittest
from pathlib import Path
from types import SimpleNamespace as NS
H=Path(__file__).resolve().parent
sys.path[:0]=[str(H)]
import pandas as pd
from pa_structural_range_trials import StructuralRangeGate
class Tests(unittest.TestCase):
 def run_gate(self,entry,known=0,phase='range',side=1,mode='structural_range_both',stop=8):
  obs=pd.DataFrame([dict(background=phase,evidence={'range_bounds':(0.,12.),'range_bounds_known_bar':known})])
  ctx=NS(bars=NS(spread=[.1]),f=NS(atr=[1.]),p=NS(costs=NS(default_spread=.1,spread_add=0.,slippage_atr=.02)))
  sig=NS(id='s',setup='range_fade',side=side,entry=entry,stop=stop,entry_type='stop')
  g=StructuralRangeGate(obs,mode);return g(sig,ctx,0),g.ledger[0]
 def test_expected_fill_drives_position(self):
  reason,row=self.run_gate(4.2,mode='structural_range_position');self.assertEqual(reason,'structural_range_entry_not_outer_third');self.assertAlmostEqual(row['expected_fill'],4.22)
 def test_future_range_is_uncovered(self):
  reason,row=self.run_gate(10,known=1);self.assertIsNone(reason);self.assertFalse(row['covered'])
 def test_channel_range_is_uncovered(self):
  reason,row=self.run_gate(10,phase='narrow_channel');self.assertIsNone(reason);self.assertFalse(row['covered'])
 def test_midpoint_space_cannot_use_remote_target(self):
  reason,row=self.run_gate(3,stop=-1,mode='structural_range_space');self.assertEqual(reason,'structural_range_midpoint_space_below_1R')
 def test_space_can_pass(self):
  reason,row=self.run_gate(2,stop=1);self.assertIsNone(reason);self.assertGreater(row['space'],row['risk'])
if __name__=='__main__':unittest.main(verbosity=2)
