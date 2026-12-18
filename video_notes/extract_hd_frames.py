# -*- coding: utf-8 -*-
"""Upgrade all 33 episode notes from 480x270 storyboard tiles to full-resolution
frames extracted directly from the downloaded 720p collection videos."""
import json, os, subprocess, glob, sys

ROOT = r"D:\project\2026\PA_Agent"
FF = r"D:\project\2026\PA_Agent\_pydeps_new\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe"
NOTES = os.path.join(ROOT, "notes")
COLL = os.path.join(ROOT, "bili_downloads", "collection")

def find_video(no):
    hits = glob.glob(os.path.join(COLL, "%02d_*.mp4" % no))
    return hits[0] if hits else None

def extract(video, sec, out):
    cmd = [FF, "-y", "-ss", str(sec), "-i", video, "-frames:v", "1",
           "-q:v", "2", "-loglevel", "error", out]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return os.path.exists(out) and os.path.getsize(out) > 5000, r.stderr[-200:] if r.stderr else ""

ok = 0; fail = []
for d in sorted(glob.glob(os.path.join(NOTES, "E*"))):
    ep = os.path.basename(d)
    no = int(ep[1:])
    info = json.load(open(os.path.join(d, "info.json"), encoding="utf-8"))
    video = find_video(no)
    if not video:
        fail.append((ep, "no video")); continue
    hd = os.path.join(d, "screenshots_hd")
    os.makedirs(hd, exist_ok=True)
    for fr in info["frames"]:
        out = os.path.join(hd, fr["file"].replace(".png", ".jpg"))
        good, err = extract(video, fr["sec"], out)
        if good:
            ok += 1
        else:
            fail.append((ep, fr["file"], err))
    print("done", ep, flush=True)
print("TOTAL_OK", ok, "FAIL", len(fail))
for f in fail[:10]:
    print("FAIL", f)
