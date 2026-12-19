"""Export reproducible synthetic phase-transition evidence, no strategy tuning."""
import sys
from pathlib import Path
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import numpy as np
import pandas as pd
from pa_engine.price_action.context import build_context

def main():
    rng=np.random.default_rng(38)
    change=rng.normal(.025,.6,1500)
    close=100+np.cumsum(change);op=np.r_[close[0],close[:-1]]
    frame=pd.DataFrame(dict(open=op,high=np.maximum(op,close)+.2,low=np.minimum(op,close)-.2,close=close),index=pd.date_range("2020-01-01",periods=1500,freq="15min",tz="UTC"))
    context=build_context(frame)
    changes=context.background.ne(context.background.shift())
    selected=[]
    for i in np.flatnonzero(changes.to_numpy()):
        row=context.iloc[int(i)]
        selected.append(dict(bar=int(i),time=str(context.index[i]),phase=row.background,direction=int(row.direction),anchor=float(row.structure_anchor),evidence=row.evidence))
    receipt=dict(source="synthetic fixture seed38, not video reconstructed OHLC",bars=len(frame),phase_counts=context.background.value_counts().to_dict(),changes=selected)
    out=Path(__file__).with_name("context_examples.json")
    out.write_text(json.dumps(receipt,indent=2,ensure_ascii=False,default=str),encoding="utf-8")
    print("Wrote phase transitions",len(selected))

if __name__=="__main__":main()
