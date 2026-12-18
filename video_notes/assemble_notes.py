# -*- coding: utf-8 -*-
"""把 notes/E<NN>/ 下的 info.json + captions.json + 截图组装成每集一份 DOCX。"""
import os, json, glob
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

ROOT = r"D:\project\2026\PA_Agent"
BASE = os.path.join(ROOT, "notes")

def set_cjk(run, font="Microsoft YaHei"):
    run.font.name = font
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    rf.set(qn("w:eastAsia"), font)

def build(info, captions):
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Microsoft YaHei"; st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

    def para(text, bold=False, italic=False, size=10.5, color=None, align=None):
        p = doc.add_paragraph()
        r = p.add_run(text); r.bold = bold; r.italic = italic; r.font.size = Pt(size)
        set_cjk(r)
        if color: r.font.color.rgb = RGBColor(*color)
        if align is not None: p.alignment = align
        return p

    def bullet(text):
        p = doc.add_paragraph(style="List Bullet")
        r = p.add_run(text); set_cjk(r); return p

    t = doc.add_heading("", level=0)
    tr = t.add_run("价格行为学｜" + info["title"].replace("【价格行为学·", "").replace("】", " "))
    set_cjk(tr)
    para("视频：" + info["title"] + "（" + info["bvid"] + "）｜UP主：沈见微的K线手记｜时长 %d:%02d" % (info["duration"]//60, info["duration"]%60), size=9, color=(90,90,90))
    para("本集位置：第 %d 集 · %s" % (info["no"], info["section"]), size=9, color=(90,90,90))
    para("说明：本笔记根据视频画面截图与UP主简介整理，用于学习价格行为学概念。原视频参考 Al Brooks 价格行为学著作，内容为个人学习整理。交易知识教学，不构成投资建议。", size=9, italic=True, color=(110,110,110))

    h = doc.add_heading("", level=1)
    hr = h.add_run("一、本集简介（UP主原文）"); set_cjk(hr)
    desc = (info.get("desc") or "").split("\n\n内容")[0].strip()
    para(desc)

    h = doc.add_heading("", level=1)
    hr = h.add_run("二、截图对照解读（按视频顺序）"); set_cjk(hr)
    cmap = {c["file"]: c for c in captions}
    for fr in info["frames"]:
        fn = fr["file"]; p = os.path.join(BASE, "E%02d" % info["no"], "screenshots", fn)
        cap = cmap.get(fn, {})
        if os.path.exists(p):
            pp = doc.add_paragraph(); pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            rr = pp.add_run(); rr.add_picture(p, width=Inches(5.6))
        cp = doc.add_paragraph(); cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cr = cp.add_run("图（%d:%02d）：%s" % (fr["sec"]//60, fr["sec"]%60, cap.get("caption","")))
        cr.italic = True; cr.font.size = Pt(9); cr.font.color.rgb = RGBColor(100,100,100); set_cjk(cr)
        para("解读：" + cap.get("note", ""))

    h = doc.add_heading("", level=1)
    hr = h.add_run("三、配套文件"); set_cjk(hr)
    bullet("本集视频：bili_downloads/collection/%02d_%s.mp4" % (info["no"], info["title"]))
    bullet("本集截图：notes/E%02d/screenshots/（14张，960×540）" % info["no"])
    para("注：截图来自 B 站官方故事板（约每5秒一帧），时间戳为近似值。", size=9, italic=True, color=(110,110,110))
    return doc

def main():
    built = []; missing = []
    for d in sorted(glob.glob(os.path.join(BASE, "E*"))):
        edir = os.path.basename(d)
        ip = os.path.join(d, "info.json"); cp = os.path.join(d, "captions.json")
        if not os.path.exists(ip) or not os.path.exists(cp):
            missing.append(edir); continue
        info = json.load(open(ip, encoding="utf-8"))
        caps = json.load(open(cp, encoding="utf-8"))
        if len(caps) != len(info["frames"]):
            missing.append(edir + " (caption count mismatch)"); continue
        doc = build(info, caps)
        out = os.path.join(ROOT, "%s_%s_图文笔记.docx" % (edir, info["title"].replace("【价格行为学·", "").replace("】", "").replace("：", "_")))
        doc.save(out)
        built.append((edir, os.path.getsize(out)))
    print("BUILT", len(built))
    for b in built: print(" ", b[0], b[1])
    if missing:
        print("MISSING", len(missing))
        for m in missing: print(" ", m)

if __name__ == "__main__":
    main()
