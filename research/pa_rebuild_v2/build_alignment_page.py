"""Generate a local searchable comparison from frozen alignment evidence."""
from pathlib import Path
import html
import json
from urllib.parse import quote

HERE=Path(__file__).resolve().parent

def build():
    a=json.loads((HERE/"note_alignment.json").read_text(encoding="utf-8"))
    assert len(a["frames"])==462
    cards=[]
    for f in a["frames"]:
        ep="E"+str(f["episode"]).zfill(2)
        old="../../../notes/"+ep+"/screenshots/"+f["file"]
        hd="../../../notes/"+ep+"/screenshots_hd/"+f["file"].replace(".png",".jpg")
        timing=f.get("top_score_time_range")
        status="黑色填充，无法定位" if f.get("storyboard_tile_black") else "静态或重复画面，多秒歧义" if f.get("ambiguous_static_or_repeated") else "候选仍需音画核实"
        cards.append("<article data-search=\""+html.escape(ep+" "+f["file"]+" "+f["quality"])+"\"><h2>"+ep+" · "+html.escape(f["file"])+"</h2><p>旧标注 "+str(f["old_time"])+" 秒　候选 "+str(f.get("proposed_time"))+" 秒　近似范围 "+html.escape(str(timing))+"</p><p>画面相似度 "+str(f["match_quality"])+" · "+status+"</p><details><summary>查看旧图注对应截图与旧时间抽取高清图</summary><div class=pair><figure><img loading=lazy src=\""+quote(old,safe="/:.")+"\"><figcaption>原故事板截图，旧图注依据</figcaption></figure><figure><img loading=lazy src=\""+quote(hd,safe="/:.")+"\"><figcaption>按旧秒数抽取的高清图，可能错位</figcaption></figure></div></details><p>"+html.escape(f.get("uncertainty",""))+"</p></article>")
    prefix='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>33集PA截图时间核查</title><style>body{font:16px/1.6 system-ui,sans-serif;background:#f6f7fa;color:#182638;max-width:1250px;margin:32px auto;padding:0 20px}header{position:sticky;top:0;background:#f6f7faed;padding:12px 0;z-index:1}h1{font-size:28px}h2{font-size:18px}input{font:inherit;padding:10px;border:1px solid #adbac9;border-radius:8px;width:min(90%,600px)}article{background:white;padding:16px 22px;margin:15px 0;border-radius:12px;border:1px solid #dce2ea}.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}figure{margin:0}img{width:100%;height:auto}figcaption{color:#526176;font-size:13px}summary{cursor:pointer;color:#1259a5}@media(max-width:700px){.pair{grid-template-columns:1fr}}</style><header><h1>33集PA旧截图与时间核查</h1><input id="search" placeholder="搜索 E01、tile011、unmatched"><span id="count"></span></header><p>共462图。所有原截图与故事板格像素一致。相似度不是概率，多数静态图无法唯一定位秒数。候选为1fps数值匹配，尚未核验全部音画。旧DOCX和图片没有被修改。</p><p><a href="NOTE_ALIGNMENT.md">方法与不确定性报告</a> · <a href="note_alignment.json">逐图证据</a> · <a href="PA_SYSTEM.md">PA体系与规则边界</a></p>'
    suffix='<script>const input=document.getElementById("search"),all=[...document.querySelectorAll("article")],count=document.getElementById("count");function filter(){let n=0;const q=input.value.toLowerCase();for(const e of all){const show=e.dataset.search.toLowerCase().includes(q);e.hidden=!show;if(show)n++}count.textContent="　显示 "+n+" / "+all.length}input.addEventListener("input",filter);filter();</script></html>'
    page=prefix+"\n".join(cards)+suffix
    page=page.replace("\\\"",chr(34))
    (HERE/"screenshot_alignment.html").write_text(page,encoding="utf-8")
    print("Wrote searchable comparison",len(cards),"cards")

if __name__=="__main__":build()
