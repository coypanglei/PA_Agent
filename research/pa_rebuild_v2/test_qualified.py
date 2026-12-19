import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import unittest
from unittest.mock import patch
from dataclasses import replace
import numpy as np
import pandas as pd
from pa_engine.price_action.qualified import run_qualified,execute_qualified
from pa_engine.price_action.reconstructed import prepare_reconstructed
from pa_engine.price_action.reconstructed import ReconstructedConfig
from pa_engine.price_action.video_entries import VideoEntryConfig
from pa_engine.price_action.opportunity import OpportunityConfig

def frame():
    rng=np.random.default_rng(38);change=rng.normal(.025,.6,350)
    close=100+np.cumsum(change);op=np.r_[close[0],close[:-1]]
    return pd.DataFrame(dict(open=op,high=np.maximum(op,close)+.2,low=np.minimum(op,close)-.2,close=close,spread=.1),index=pd.date_range("2020-01-01",periods=350,freq="15min",tz="UTC"))

def cfg():return ReconstructedConfig(entry_config=VideoEntryConfig(tick_size=.01,bar_duration="15min"))

class QualifiedTests(unittest.TestCase):
    def test_retains_every_candidate_and_rejection_reason(self):
        f=frame();out=run_qualified(f,cfg())
        self.assertGreater(len(out.signals),0)
        reject=out.signals.status_reason.str.startswith("OPPORTUNITY.")
        self.assertGreater(reject.sum(),0)
        self.assertEqual(out.summary["opportunity_rejections"],reject.sum())
        self.assertFalse(out.summary["profitability_verified"])
        for _,q in out.signals.loc[reject].iterrows():
            self.assertFalse(q.evidence["opportunity_audit"]["eligible"])
    def test_prefix_decisions_and_future_perturbation(self):
        f=frame();c=cfg();full=run_qualified(f,c)
        n=220;prefix=run_qualified(f.iloc[:n],c)
        columns=["signal_id","bar","side","entry","stop","target","trade_eligible"]
        pd.testing.assert_frame_equal(prefix.signals[columns].reset_index(drop=True),full.signals.loc[full.signals.bar<n,columns].reset_index(drop=True),check_dtype=False)
        changed=f.copy();changed.iloc[n:]*=2
        other=run_qualified(changed,c)
        pd.testing.assert_frame_equal(other.signals.loc[other.signals.bar<n,columns].reset_index(drop=True),prefix.signals[columns].reset_index(drop=True),check_dtype=False)
        pd.testing.assert_frame_equal(prefix.trades,full.trades.loc[full.trades.exit_bar<n].reset_index(drop=True),check_dtype=False)
    def test_no_post_trigger_risk_rejection_policy(self):
        out=run_qualified(frame(),cfg())
        self.assertNotIn("EX.FILL_RISK_OR_TARGET",out.signals.status_reason.tolist())
    def test_explicit_cached_execution_exactly_matches_public_run(self):
        f=frame();c=cfg()
        a=run_qualified(f,c)
        features,ann,context,structure=prepare_reconstructed(f,c)
        b=execute_qualified(features,ann,context,structure,c)
        pd.testing.assert_frame_equal(a.trades,b.trades)
        pd.testing.assert_frame_equal(a.signals,b.signals)
        pd.testing.assert_frame_equal(a.journal,b.journal)
        self.assertEqual(a.summary,b.summary)
    def test_empty_frame_and_original_input_unchanged(self):
        f=frame();before=f.copy(deep=True)
        run_qualified(f,cfg())
        pd.testing.assert_frame_equal(f,before)
        empty=run_qualified(f.iloc[:0],cfg())
        self.assertTrue(empty.signals.empty);self.assertTrue(empty.trades.empty)
    def test_requires_context_managed_policy(self):
        for c in (replace(cfg(),managed=False),replace(cfg(),background_mode="ema")):
            with self.assertRaises(ValueError):run_qualified(frame(),c)

if __name__=="__main__":unittest.main()
