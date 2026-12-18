"""Offline same-bar polling benchmark with fake MT5 and temporary state."""
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from pa_engine.config import load_params
from pa_engine.live.runner import LiveRunner, LiveConfig
from pa_engine.data.store import load_df, frame_from_df, SymbolSpec
from pa_engine.features.compute import compute_features
from pa_engine.data.server_time import utc_ms_to_server_ms
import numpy as np

p=load_params("v062")
df=load_df("XAUUSD","M15").tail(30000).reset_index(drop=True)
bars=frame_from_df(df,"M15")
f=compute_features(bars,p.features,p.regime)
now=int(bars.ts[-1])+bars.tf_ms+1000
dtype=[("time","i8"),("open","f8"),("high","f8"),("low","f8"),("close","f8"),("tick_volume","i8"),("spread","i4")]
rates=np.zeros(2,dtype=dtype)
rates["time"]=[utc_ms_to_server_ms(int(bars.ts[-1]))//1000,utc_ms_to_server_ms(int(bars.ts[-1])+bars.tf_ms)//1000]
for key in ("open","high","low","close"):
    rates[key]=2000
r=LiveRunner.__new__(LiveRunner)
r.p=p
r.cfg=LiveConfig(store_bars=False)
r.tf="M15"
r.tf_ms=bars.tf_ms
r.spec=SymbolSpec("XAUUSD")
r._prepared_bars=bars
r._prepared_features=f
r.state=SimpleNamespace(last_bar_ts=int(bars.ts[-1]))
r.engine=Mock()
r.broker=Mock()
r.broker.pending.return_value=[]
r.broker.positions.return_value=[]
r._connect=Mock()
r._recover_clock_actions=Mock()
r.mt5=SimpleNamespace(TIMEFRAME_M15=15,copy_rates_from_pos=Mock(return_value=rates))
r._bars=Mock(side_effect=AssertionError("no long-window read on same bar"))
values=[]
with patch("pa_engine.live.runner._now_ms",return_value=now),patch("pa_engine.live.runner.load_df",side_effect=AssertionError("no parquet read")):
    for _ in range(100):
        start=time.perf_counter()
        assert r.step() is False
        values.append((time.perf_counter()-start)*1000)
print(json.dumps({"kind":"offline fake-MT5 same-bar polling","runs":100,"median_ms":statistics.median(values),"min_ms":min(values),"max_ms":max(values),"history_reads":r._bars.call_count,"requested_bars":sorted({c.args[-1] for c in r.mt5.copy_rates_from_pos.call_args_list}),"broker_sync_calls":r.broker.sync.call_count},indent=2))
