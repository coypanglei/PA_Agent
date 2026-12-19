import sys,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import numpy as np
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1]),str(HERE.parents[2]/'_pydeps')]
from pa_definition_trials import reclaim_scan,RangeOuterThirds

class DefinitionTests(unittest.TestCase):
    def ctx(self,closes):
        b=NS(close=np.array(closes,float),open=np.array([100.,101.,101.]),high=np.array([101.,103.,102.]),low=np.array([99.,100.,99.]),tick=.01)
        p=NS(max_bars=2,sides=[-1],min_pierce_atr=.2,sl_buffer_atr=.1,entry_valid_bars=2)
        zone=NS(id='z',born_idx=0,low=99.,high=101.,kind='unit')
        return NS(p=NS(setups=NS(failed_breakout=p)),bars=b,f=NS(atr=np.ones(3)),zones=lambda i:[zone])
    def test_wick_only_is_not_close_break(self):
        with patch('pa_definition_trials.make_signal',return_value=NS(id='s')):
            self.assertEqual(reclaim_scan(self.ctx([100,100.5,100]),2),[])
    def test_outside_close_then_reclaim_is_ordered(self):
        ledger=[]
        with patch('pa_definition_trials.make_signal',return_value=NS(id='s')):
            self.assertEqual(len(reclaim_scan(self.ctx([100,102,100]),2,ledger=ledger)),1)
        self.assertEqual(ledger[0]['outside_bar'],1)
    def test_color_quality_is_separate_from_event(self):
        c=self.ctx([100,102,100.5]);c.bars.open[2]=100.
        with patch('pa_definition_trials.make_signal',return_value=NS(id='s')):
            self.assertEqual(reclaim_scan(c,2),[])
            self.assertEqual(len(reclaim_scan(c,2,any_color=True)),1)
    def test_zone_born_after_event_cannot_qualify(self):
        c=self.ctx([100,102,100]);c.zones=lambda i:[NS(id='late',born_idx=1,low=99.,high=101.,kind='unit')]
        self.assertEqual(reclaim_scan(c,2),[])
    def test_range_position_uses_entry_not_signal_close(self):
        b=NS(low=np.zeros(61),high=np.full(61,9.));ctx=NS(bars=b)
        gate=RangeOuterThirds();s=NS(id='s',setup='range_fade',side=1,entry=4.)
        self.assertEqual(gate(s,ctx,60),'pa_range_entry_not_outer_third')
        s.entry=2.;self.assertIsNone(gate(s,ctx,60))

if __name__=='__main__':unittest.main(verbosity=2)
