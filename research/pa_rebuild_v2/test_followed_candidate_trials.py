import sys,unittest
from pathlib import Path
from types import SimpleNamespace as NS
H=Path(__file__).resolve().parent
sys.path[:0]=[str(H),str(H.parents[1]),str(H.parents[2]/'_pydeps')]
from pa_followed_candidate_trials import followed_episode
class Tests(unittest.TestCase):
 def run_event(self,c,o=None,born=0):
  b=NS(close=c,open=o if o is not None else c)
  return followed_episode(NS(bars=b),len(c)-1,NS(low=99.,high=101.,born_idx=born),-1)
 def test_three_stage_episode(self):
  e=self.run_event([100,102,103,100],[100,101,102,101]);self.assertEqual((e['start'],e['follow'],e['reclaim']),(1,2,3))
 def test_single_outside_is_insufficient(self):self.assertIsNone(self.run_event([100,100,102,100]))
 def test_old_episode_cannot_qualify_new_wick(self):self.assertIsNone(self.run_event([100,102,103,100,100],[100,101,102,101,101]))
 def test_late_zone_rejected(self):self.assertIsNone(self.run_event([100,102,103,100],[100,101,102,101],born=1))
 def test_missing_inside_origin_rejected(self):self.assertIsNone(self.run_event([102,103,104,100],[101,102,103,101]))
if __name__=='__main__':unittest.main(verbosity=2)
