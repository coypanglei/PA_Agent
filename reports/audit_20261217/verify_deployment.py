"""Read-only bounded deployment verification through a new closed bar."""
import json
from pathlib import Path
import time
root=Path(__file__).resolve().parents[2]
health=root/"logs/engine/v062/health.json"
state=root/"data/engine_state_v062.json"
start=time.time()
initial=json.loads(health.read_text(encoding="utf-8"))["last_bar_ts"]
while time.time()-start<210:
    try:
        h=json.loads(health.read_text(encoding="utf-8"))
        s=json.loads(state.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        time.sleep(2)
        continue
    age=time.time()-int(h.get("last_success_ts") or 0)/1000
    if int(h.get("errors",0))>=3:
        print(json.dumps({"ok":False,"health":h,"state":s},ensure_ascii=True),flush=True)
        raise SystemExit(2)
    if h["last_bar_ts"]>initial and age<45 and s.get("account_key")=="TradeMaxGlobal-Demo:60142716":
        print(json.dumps({"ok":True,"elapsed_s":round(time.time()-start,1),"health":h,"state":s},ensure_ascii=True,indent=2),flush=True)
        break
    time.sleep(5)
else:
    print(json.dumps({"ok":False,"reason":"new bar verification timeout","health":h},ensure_ascii=True))
    raise SystemExit(3)
