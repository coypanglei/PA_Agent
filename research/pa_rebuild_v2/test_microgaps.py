import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import unittest
import pandas as pd
from pa_engine.price_action.gaps import GapConfig,observe_microgaps

def fixture():
    return pd.DataFrame([(10,11,9,10),(10,13,10,12.8),(12,13,11,12),(12,12.5,11,11.8),(11.8,12,10.9,11.2)],columns=["open","high","low","close"],index=pd.date_range("2025-01-01",periods=5,freq="15min",tz="UTC"))

class MicrogapTests(unittest.TestCase):
    def test_equality_kept_until_strict_breach(self):
        out=observe_microgaps(fixture())
        self.assertEqual(out.iloc[1].up_count,0)
        self.assertEqual(out.iloc[2].up_count,1)
        self.assertTrue(out.iloc[2].active[0]["equality"])
        self.assertEqual(out.iloc[3].up_count,1)
        self.assertEqual(out.iloc[4].up_count,0)
    def test_prefix_suffix_and_mirror(self):
        f=fixture();full=observe_microgaps(f)
        for n in range(1,len(f)+1):
            pd.testing.assert_frame_equal(observe_microgaps(f.iloc[:n]),full.iloc[:n])
            changed=f.copy();changed.iloc[n:]*=3
            pd.testing.assert_frame_equal(observe_microgaps(changed).iloc[:n],full.iloc[:n])
        m=f.copy();m["open"]=-f.open;m["close"]=-f.close;m["high"]=-f.low;m["low"]=-f.high
        mirrored=observe_microgaps(m)
        self.assertEqual(mirrored.iloc[2].down_count,1)
        self.assertEqual(mirrored.iloc[4].down_count,0)
    def test_positive_gap_touch_and_breach(self):
        f=fixture();f.iloc[2]=[12,13,11.5,12]
        out=observe_microgaps(f)
        self.assertEqual(out.iloc[2].active[0]["remaining"],.5)
        self.assertEqual(out.iloc[3].active[0]["remaining"],0)
        self.assertEqual(out.iloc[4].up_count,0)
    def test_middle_direction_and_expiry(self):
        f=fixture().iloc[:4];f.iloc[3]=[12,13,11.5,12]
        out=observe_microgaps(f,GapConfig(lifetime_bars=1))
        self.assertEqual(out.iloc[3].up_count,1)
        f=pd.concat([f,pd.DataFrame([[12,13,11.5,12]],columns=f.columns,index=[f.index[-1]+pd.Timedelta(minutes=15)])])
        self.assertEqual(observe_microgaps(f,GapConfig(lifetime_bars=1)).iloc[-1].up_count,0)
        flat=fixture();flat.iloc[1]=[12,13,10,12]
        self.assertEqual(observe_microgaps(flat).iloc[2].up_count,0)
    def test_validation_empty(self):
        for kw in ({"middle_body_min":True},{"middle_body_min":float("nan")},{"lifetime_bars":0}):
            with self.assertRaises(ValueError):GapConfig(**kw)
        self.assertTrue(observe_microgaps(fixture().iloc[:0]).empty)

if __name__=="__main__":unittest.main()
