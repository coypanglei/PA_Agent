"""Validate local episode evidence, file links and declared transcript hashes."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]

def check():
    errors=[]
    manifest=json.loads((HERE/"video_transcripts"/"manifest.json").read_text(encoding="utf-8-sig"))
    episodes=manifest["episodes"]
    if len(episodes)!=33:
        errors.append("Expected 33 source episodes")
    for episode in episodes:
        name=episode["episode"]
        raw=HERE/"video_transcripts"/(name+".jsonl")
        payload=raw.read_bytes()
        actual=hashlib.sha256(payload).hexdigest()
        expected=episode.get("hash",{}).get("transcript")
        if actual!=expected:
            errors.append(name+" transcript hash mismatch")
        rows=[json.loads(line) for line in payload.decode("utf-8-sig").splitlines()]
        if len(rows)!=episode["samples"]:
            errors.append(name+" sample count mismatch")
        if [row.get("sample_time") for row in rows]!=list(range(len(rows))):
            errors.append(name+" noncontiguous sample clock")
        review=HERE/"episode_reviews"/(name+".md")
        if not review.exists():
            errors.append(name+" review missing")
    markdown=list(HERE.glob("*.md"))+list((HERE/"episode_reviews").glob("*.md"))
    for path in markdown:
        text=path.read_text(encoding="utf-8-sig")
        for destination in re.findall(r"\]\(<?([^>\n]+?)>?\)",text):
            if destination.startswith(("http://","https://","#")):
                continue
            target=unquote(destination.split("#",1)[0])
            linked=Path(target) if Path(target).is_absolute() else path.parent/target
            if not linked.exists():
                errors.append(str(path.relative_to(HERE))+" broken link "+destination)
            elif "#L" in destination and linked.is_file():
                fragment=destination.split("#L",1)[1]
                nums=re.findall(r"[0-9]+",fragment)
                try:
                    count=len(linked.read_text(encoding="utf-8-sig").splitlines())
                    if any(int(number)>count or int(number)<1 for number in nums):
                        errors.append(str(path.relative_to(HERE))+" invalid line reference "+destination)
                except UnicodeDecodeError:
                    pass
    report={"episodes":len(episodes),"samples":sum(ep["samples"] for ep in episodes),"reviews":len(list((HERE/"episode_reviews").glob("E??.md"))),"markdown_checked":len(markdown),"errors":errors}
    (HERE/"evidence_check.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return not errors

if __name__=="__main__":
    raise SystemExit(0 if check() else 1)
