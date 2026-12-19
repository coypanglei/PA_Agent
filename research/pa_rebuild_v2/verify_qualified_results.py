"""Independent read-only verification of finalized qualified CSVs and source identity."""
import hashlib
import json
from pathlib import Path
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def main():
    dest=HERE/"qualified_full"
    start=json.loads((dest/"source_start.json").read_text(encoding="utf-8"))
    end=json.loads((dest/"source_end.json").read_text(encoding="utf-8"))
    assert end["matches_start"] and start==end["hashes"]
    for path,revision in start.items():
        assert hashlib.sha256((ROOT/Path(path)).read_bytes()).hexdigest()==revision,path
    old=json.loads((dest/"old_sources.json").read_text(encoding="utf-8"))["sha256"]
    for path,revision in old.items():
        assert hashlib.sha256((ROOT/Path(path)).read_bytes()).hexdigest()==revision,path
    rows=json.loads((dest/"results.json").read_text(encoding="utf-8"))
    result=[]
    for case in ("baseline","qualified","qualified2x","compound","compound2x"):
        trades=pd.read_csv(dest/(case+"_trades.csv"),float_precision="round_trip")
        full=next(r for r in rows if r["case"]==case and r["split"]=="full")
        assert len(trades)==full["trades"]
        assert np.isclose(trades.r_multiple.sum(),full["sum_r"],rtol=0,atol=1e-10)
        initial=10000 if case.startswith("compound") else 1e9
        equity=np.r_[initial,initial+trades.net_pnl.cumsum().to_numpy()]
        dd=float((equity/np.maximum.accumulate(equity)-1).min())
        assert np.isclose(dd,full["closed_equity_max_drawdown_fraction"],rtol=0,atol=1e-12)
        assert np.isclose(equity[-1],full["ending_closed_equity"],rtol=0,atol=1e-6)
        result.append(dict(case=case,trades=len(trades),sum_r=float(trades.r_multiple.sum()),ending_closed_equity=float(equity[-1]),drawdown_fraction=dd))
    receipt=dict(source_items=len(start),old_items=len(old),source_and_old_inputs_verified=True,all_cases_verified=True,cases=result)
    (HERE/"qualified_verification.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    print(json.dumps(receipt,indent=2))

if __name__=="__main__":main()
