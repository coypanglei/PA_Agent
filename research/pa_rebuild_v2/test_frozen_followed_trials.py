import sys,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
H=Path(__file__).resolve().parent
sys.path[:0]=[str(H),str(H.parents[1]),str(H.parents[2]/'_pydeps')]
import numpy as np
from pa_frozen_followed_trials import AddFrozenFollowedReclaim
class Tests(unittest.TestCase):
    def fixture(self):
        z=NS(id='old',low=99.,high=101.,born_idx=0,sources=('old',),kind='unit')
        b=NS(close=np.array([100.,102.,103.,100.]),open=np.array([100.,101.,102.,101.]),
             low=np.array([99.,101.,102.,99.]),high=np.array([101.,103.,104.,102.]),tick=.01)
        c=NS(bars=b,f=NS(atr=np.ones(4)),p=NS(zones=None,setups=NS(failed_breakout=NS(sides=[-1],min_pierce_atr=.2,sl_buffer_atr=.1,entry_valid_bars=2))))
        return c,z
    def test_uses_prebreak_snapshot_even_when_current_zone_changes(self):
        c,z=self.fixture();g=AddFrozenFollowedReclaim(lambda c,i:[])
        def zones(b,f,i,p):
            return [z] if i==0 else [NS(id='new',low=90.,high=110.,born_idx=1,sources=('new',),kind='unit')]
        with patch('pa_frozen_followed_trials.zones_at',side_effect=zones),patch('pa_frozen_followed_trials.make_signal',return_value=NS(id='s')) as make:
            out=g(c,3)
        self.assertEqual(len(out),1);self.assertEqual(make.call_args.kwargs['zone_id'],'old')
        self.assertEqual(g.ledger[0]['evidence']['level'],101.)
        self.assertEqual(g.ledger[0]['evidence']['zone_known_bar'],0)
    def test_original_candidate_preserved_and_no_duplicate_zone_side(self):
        c,z=self.fixture();s=NS(id='base',zone_id='old',side=-1);g=AddFrozenFollowedReclaim(lambda c,i:[s])
        with patch('pa_frozen_followed_trials.zones_at',return_value=[z]):out=g(c,3)
        self.assertEqual(out,[s]);self.assertEqual(g.ledger,[])
    def test_no_snapshot_from_after_break(self):
        c,z=self.fixture();g=AddFrozenFollowedReclaim(lambda c,i:[])
        with patch('pa_frozen_followed_trials.zones_at',return_value=[]) as zones:out=g(c,3)
        self.assertEqual(out,[]);self.assertTrue(all(x.args[2]<3 for x in zones.call_args_list))
    def test_inside_close_terminates_episode(self):
        c,z=self.fixture();c.bars.close[2]=100.;g=AddFrozenFollowedReclaim(lambda c,i:[])
        with patch('pa_frozen_followed_trials.zones_at',return_value=[z]):self.assertEqual(g(c,3),[])
if __name__=='__main__':unittest.main(verbosity=2)
