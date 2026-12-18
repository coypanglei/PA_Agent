# -*- coding: utf-8 -*-
"""下载 B 站合集《价格行为学》(season 9543936) 全部视频。
用法：python download_collection.py
依赖：仅 Python 标准库（无需 yt-dlp / ffmpeg）。
原理：调用 B 站官方 API 拿到每个视频 cid 的直链 MP4，然后流式下载。
"""
import urllib.request, json, os, re

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
      "Referer": "https://www.bilibili.com/video/BV1mMC2zvEcY/"}
OUT = r"D:\project\2026\PA_Agent\bili_downloads\collection"
os.makedirs(OUT, exist_ok=True)

def getj(url):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read())

# 1) 读取之前保存的完整 metadata
meta = json.load(open(r"D:\project\2026\PA_Agent\_bili_meta.json", encoding="utf-8"))
episodes = []
for sec in meta["season"]["sections"]:
    for ep in sec["episodes"]:
        if ep.get("bvid") and ep.get("cid"):
            episodes.append((sec["title"], ep))

def safe(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name)[:80]

print("共 %d 集，开始下载到 %s" % (len(episodes), OUT))
for i, (section, ep) in enumerate(episodes, 1):
    bvid, cid = ep["bvid"], ep["cid"]
    title = safe("%02d_%s" % (i, ep["title"]))
    dest = os.path.join(OUT, title + ".mp4")
    if os.path.exists(dest) and os.path.getsize(dest) > 100000:
        print("[跳过]", title); continue
    try:
        d = getj("https://api.bilibili.com/x/player/playurl?bvid=%s&cid=%s&qn=64&fnval=0&fnver=0&fourk=0" % (bvid, cid))
        url = d["data"]["durl"][0]["url"]
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r, open(dest, "wb") as f:
            while True:
                chunk = r.read(1024 * 512)
                if not chunk: break
                f.write(chunk)
        print("[完成]", title, os.path.getsize(dest), "bytes")
    except Exception as e:
        print("[失败]", title, type(e).__name__, str(e)[:120])
print("全部完成。")
