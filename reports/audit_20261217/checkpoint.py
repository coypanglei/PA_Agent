"""Create a deployment checkpoint without copying API credentials."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

root=Path(__file__).resolve().parents[2]
stamp=dt.datetime.now().strftime("%Y%m%d_%H%M%S")
dest=root/"backups"/("audit_deploy_"+stamp)
dest.mkdir(parents=True,exist_ok=False)
files=[]
for folder in ("pa_engine","pa_agent","tests","config/engine"):
    for p in (root/folder).rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc",):
            files.append(p)
for name in ("pyproject.toml","tools/eng_live.py","tools/start_engine_live.ps1","tools/stop_engine_live.ps1",
             "data/engine_state_v062.json","logs/engine/v062/health.json","logs/engine/v062/events.jsonl",
             "logs/engine/v062/trades.jsonl","logs/engine/v062/stderr.log","logs/engine/v062/stdout.log"):
    p=root/name
    if p.is_file(): files.append(p)
manifest={"created":stamp,"stage":"pre_restart_new_source_checkpoint","tag":"v062","files":{}}
with zipfile.ZipFile(dest/"checkpoint.zip","w",compression=zipfile.ZIP_DEFLATED) as z:
    for p in sorted(set(files)):
        data=p.read_bytes()
        name=p.relative_to(root).as_posix()
        z.writestr(name,data)
        manifest["files"][name]={"sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data)}
for args,name in ((["git","diff","--binary"],"working_tree.patch"),(["git","status","--short"],"git_status.txt")):
    result=subprocess.run(args,cwd=root,capture_output=True,check=True)
    (dest/name).write_bytes(result.stdout)
(dest/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
with zipfile.ZipFile(dest/"checkpoint.zip") as z:
    if z.testzip() is not None: raise RuntimeError("checkpoint CRC validation failed")
print(json.dumps({"checkpoint":str(dest),"file_count":len(manifest["files"]),"archive_bytes":(dest/"checkpoint.zip").stat().st_size,"verified":True}))
