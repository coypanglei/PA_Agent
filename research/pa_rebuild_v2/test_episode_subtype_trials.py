import sys,unittest
from pathlib import Path
from types import SimpleNamespace as NS
H=Path(__file__).resolve().parent;sys.path.insert(0,str(H))
from pa_episode_subtype_trials import classify_event,EventSubtypeFilter
class Tests(unittest.TestCase):
    def ctx(self,closes,opens=None,born=0,side=-1):
        b=NS(close=closes,open=opens if opens is not None else closes)
        z=NS(id='z',low=99.,high=101.,born_idx=born)
        return NS(bars=b,zones=lambda i:[z]),NS(id='s',zone_id='z',side=side,setup='failed_breakout',meta={})
    def test_wick_only_has_no_prior_outside_close(self):
        c,s=self.ctx([100,100.5,100]);self.assertEqual(classify_event(s,c,2)['category'],'wick_only')
    def test_single_close_break_has_no_follow(self):
        c,s=self.ctx([100,102,100]);self.assertEqual(classify_event(s,c,2)['category'],'close_without_follow')
    def test_follow_is_separate_completed_bar(self):
        c,s=self.ctx([100,102,103,100],[100,101,102,101]);e=classify_event(s,c,3)
        self.assertEqual(e['category'],'followed_reclaim');self.assertEqual(e['follow_pairs'],[(1,2)])
    def test_current_reclaim_bar_is_not_follow_bar(self):
        c,s=self.ctx([100,102,100],[100,101,102]);self.assertEqual(classify_event(s,c,2)['follow_pairs'],[])
    def test_zone_birth_excludes_older_outside_closes(self):
        c,s=self.ctx([102,103,100,100],born=2);self.assertEqual(classify_event(s,c,3)['category'],'wick_only')
    def test_future_suffix_never_changes_past(self):
        c,s=self.ctx([100,102,103,100,900],[100,101,102,101,900]);a=classify_event(s,c,3)
        c.bars.close[-1]=-900;self.assertEqual(a,classify_event(s,c,3))
    def test_unknown_zone_remains_explicit(self):
        c,s=self.ctx([100,102,100]);c.zones=lambda i:[];g=EventSubtypeFilter('baseline')
        self.assertIsNone(g(s,c,2));self.assertEqual(s.meta['pa_event_subtype']['category'],'unknown')
    def test_old_followed_episode_cannot_pollute_new_wick(self):
        c,s=self.ctx([100,102,103,100,100],[100,101,102,101,101])
        e=classify_event(s,c,4)
        self.assertEqual(e['category'],'wick_only');self.assertEqual(e['follow_pairs'],[])
    def test_old_followed_episode_cannot_pollute_new_single_close(self):
        c,s=self.ctx([100,102,103,100,102,100],[100,101,102,101,101,101])
        e=classify_event(s,c,5)
        self.assertEqual(e['category'],'close_without_follow');self.assertEqual(e['outside_bars'],[4])
    def test_left_censored_episode_is_recorded(self):
        c,s=self.ctx([102,103,100],[101,102,101]);e=classify_event(s,c,2)
        self.assertTrue(e['episode_left_censored'])
if __name__=='__main__':unittest.main(verbosity=2)