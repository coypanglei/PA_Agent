# -*- coding: utf-8 -*-
import os
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

BASE = r"D:\project\2026\PA_Agent\bili_downloads"
SHOTS = os.path.join(BASE, "screenshots")
OUT = r"D:\project\2026\PA_Agent\双顶和双底_图文笔记.docx"

def set_cjk(run, font="Microsoft YaHei"):
    run.font.name = font
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        from docx.oxml import OxmlElement
        rf = OxmlElement("w:rFonts"); rpr.append(rf)
    rf.set(qn("w:eastAsia"), font)

doc = Document()
# base style
st = doc.styles["Normal"]
st.font.name = "Microsoft YaHei"; st.font.size = Pt(10.5)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

def heading(text, level=1):
    p = doc.add_heading(text, level=level)
    for r in p.runs: set_cjk(r)
    return p

def para(text, bold=False, italic=False, size=10.5, color=None, align=None):
    p = doc.add_paragraph()
    r = p.add_run(text); r.bold = bold; r.italic = italic; r.font.size = Pt(size)
    set_cjk(r)
    if color: r.font.color.rgb = RGBColor(*color)
    if align is not None: p.alignment = align
    return p

def bullet(text, level=0):
    p = doc.add_paragraph(style="List Bullet" if level == 0 else "List Bullet 2")
    r = p.add_run(text); set_cjk(r); return p

def shot(fname, caption, note):
    path = os.path.join(SHOTS, fname)
    if not os.path.exists(path):
        para("[缺失截图: " + fname + "]", color=(200,0,0)); return
    p = doc.add_paragraph(); p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(); r.add_picture(path, width=Inches(5.6))
    cap = doc.add_paragraph(); cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cr = cap.add_run("图：" + caption); cr.italic = True; cr.font.size = Pt(9); cr.font.color.rgb = RGBColor(100,100,100); set_cjk(cr)
    para("解读：" + note)

# ====== Title ======
t = doc.add_heading("", level=0)
tr = t.add_run("价格行为学·形态｜双顶和双底 —— 视频截图图文笔记")
set_cjk(tr)
para("视频：【价格行为学·形态】双顶和双底（BV1mMC2zvEcY）｜UP主：沈见微的K线手记｜时长 13:55", size=9, color=(90,90,90))
para("说明：本笔记根据视频画面截图与UP主简介整理，用于学习价格行为学概念。原视频参考 Al Brooks 价格行为学著作，内容为个人学习整理。交易知识教学，不构成投资建议。", size=9, italic=True, color=(110,110,110))
para("来源链接：https://b23.tv/Gjx7g1a  ｜  视频已下载至 bili_downloads/double_top_bottom.mp4（18.8MB，720p）", size=9, color=(90,90,90))

# ====== 1 导览 ======
heading("一、视频讲了什么：整体脉络", 1)
para("这期视频的核心观点：实盘里很少有教科书式的完美双顶/双底。 Price Action（价格行为学）看重“行为逻辑”而不是图形是否漂亮——所以定义要放宽，因为很多程序化交易系统也是按“宽松定义”来识别双顶双底的。")
bullet("两个高点（或两个低点）不需要完全等高；只要大致在同一区域、且是对同一阻挡/支撑位的两次测试即可。")
bullet("顺着大趋势回调里出现的小双顶/小双底，往往就是“旗形 / 高一高-低二低（HL/HH）”结构，不是主要反转。")
bullet("真正的双顶/双底，关键在颈线被有效突破（跌破/升破）之后的等距目标（Measured Move）。")
bullet("还要识别“三次测试”与三角形、双底牛旗等变形，避免把趋势中的小整理误判为顶部/底部反转。")
para("视频自带章节大致为：01 第二次尝试突破 / 多数反转；02 回调与支撑；03 小的是旗形（顺势回调）；04 颈线与等距目标；05 三重；06 再次测试；以及最后的“本期要点卡”。", size=9, color=(90,90,90))

# ====== 2 截图与解读 ======
heading("二、截图对照解读（按视频顺序）", 1)

shot("shot_0025_tile005.png", "00:25｜开篇：大趋势反转 vs 双重顶底反转", 
     "视频先区分两类反转：大趋势反转（Major Trend Reversal）和双重顶底反转。多数“双顶”其实发生在趋势末端，是对前高阻力位的第二次测试失败。左图是一段上涨后第一次尝试突破失败的示意。")

shot("shot_0100_tile012.png", "01:00｜第33、34根K线走出大阴线并跌破", 
     "在上涨通道中，价格第一次尝试创出新高后失败，第33-34根K线出现大阴线向下。作者用“第N根K线”的方式精确定位关键K线，强调读图要落到具体K线而不是模糊地看形态。")

shot("shot_0140_tile020.png", "01:40｜两次测试同一高点的几种形态（并非标准M头）", 
     "四张小图展示：①等高双顶、②第二顶略高（衰竭新高）、③第二顶略低、以及失败的形态。重点是：第二次上攻未能延续，形成“更低高点”或“等高高点”，背后是买盘力量衰竭。")

shot("shot_0230_tile030.png", "02:30｜测试的这一侧陡停住：三种高度关系", 
     "①略低、②一样高、③略高。双顶的两个高点相差不需要精确一致，常见的是第二个头比第一个略高（多头尝试突破但失败），或略低（买盘更弱）。看到“测试前高失败”比看到“完美等高”更重要。")

shot("shot_0320_tile040.png", "03:20｜第1根一路涨到第15根新高：顺势中的测试", 
     "上涨趋势中第15根K线创出高点，随后出现回调。这里强调：双顶/双底的构件（两个高/低点）在趋势中很常见，但不能直接当作反转——要看后续是否跌破颈线。")

shot("shot_0345_tile045.png", "03:45｜卖在高点的多头开始怀疑趋势是否终结", 
     "当第二次冲高失败、价格跌破前一根支撑时，原本追多的交易者开始怀疑趋势结束。价格行为学关注“谁被套、谁在止损”——新高的买盘被套，是后续下跌动能的来源。")

shot("shot_0420_tile052.png", "04:20｜底部双底：把图倒过来，逻辑完全一样", 
     "双底是双顶的镜像：下跌趋势中两次测试同一支撑位，第二次未创新低或快速收回，随后突破颈线。识别逻辑与双顶一致，方向相反。")

shot("shot_0445_tile057.png", "04:45｜顺势趋势中间的回调里：小双顶双底", 
     "在上涨/下跌的“趋势中间”出现的两个高/低点，多数是旗形（Flag）或高一高/低二低结构，属于顺势延续，而非反转。把小双顶当大顶做空，是常见错误。")

shot("shot_0520_tile064.png", "05:20｜第14、19根的双底发生在下跌之后", 
     "图中下跌后出现的两个低点（第14、第19根附近）构成小双底，但随后价格突破颈线确认。注意区分：它出现在下跌之后，属于反转/回调买入信号，而不是上涨趋势中途的整理。")

shot("shot_0600_tile072.png", "06:00｜可以叫 ABC 反弹（A-B-C 调整）", 
     "双底的两个低点加中间的高点，本质上可看作 A-B-C 三浪调整结构。用波浪/ABC 视角看，有助于理解为什么第二次测试前低后往往出现反弹。")

shot("shot_0640_tile080.png", "06:40｜也就是变成菱形或看着像区间", 
     "当第二次测试失败后价格没有立刻突破，而是横向震荡，双底会演变成区间（Trading Range）或菱形等持续形态。形态的“结局”取决于颈线是否被有效突破。")

shot("shot_0730_tile090.png", "07:30｜底部反转不等于没行情", 
     "即使底部反转形态不标准，也可能出现一段不错的上涨。作者提醒：不要只盯着“标准图形”，要看价格是否展现出“买方接管”的行为（连续阳线、突破颈线、回踩不破）。")

shot("shot_0755_tile095.png", "07:55｜中间第30根的低点就是颈线（双顶示例）", 
     "双顶的颈线是两个高点之间那个回调低点。图中标注第30根K线的低点为颈线位——一旦价格跌破它，双顶才真正成立。画颈线是判断双顶最关键的一步。")

shot("shot_0840_tile104.png", "08:40｜跌破颈线后：用等距目标量出空间", 
     "双顶的最小下跌目标 = 颈线 −（双顶最高点 − 颈线），即从颈线向下投射形态高度。图中右侧竖线标出“等距目标”位置。这是双顶/双底形态最有实操价值的部分。")

shot("shot_0910_tile110.png", "09:10｜第43根大阴线一口气跌到了近目标", 
     "价格用一根大阴线直接到达等距目标附近——这也说明等距目标是“最小目标”，行情可能一次走完，也可能继续延伸。目标是参考，不是精确预测。")

shot("shot_1000_tile120.png", "10:00｜出现三次测试时的几种形态", 
     "除了两次测试，市场还常出现三次测试（三次探顶/三次探底）。三推结构往往比双顶/双底更可靠，因为第三次失败意味着反复尝试的一方彻底放弃。")

shot("shot_1050_tile130.png", "10:50｜三角形态：往上往下突破的机会都不多", 
     "双顶的双高点如果逐渐收敛、成交量萎缩，会演变成三角形。三角形属于持续/整理形态，向上或向下突破的确定性都下降，需要等待突破方向明确。")

shot("shot_1140_tile140.png", "11:40｜双底牛旗：上涨趋势中的多头 Flags", 
     "在上涨趋势的高位出现的“双底”形态，经常是牛旗（Bull Flag）——顺势延续，而不是主要底部反转。图中标注“前面涨幅在高处的多头…”“…再冲高”。位置决定性质：同样形状，在不同趋势背景下含义不同。")

shot("shot_1230_tile150.png", "12:30｜市场通常会尝试反方向（假突破/陷阱）", 
     "突破颈线后常有反抽（Throwback / Pullback）：跌破颈线后回抽颈线、或突破后回踩颈线。只要回抽不重新站回/跌破颈线，形态依然有效。反抽是常见的“陷阱”，也是二次入场机会。")

shot("shot_1320_tile160.png", "13:20｜本期要点卡（视频总结九宫格）", 
     "视频最后用九宫格总结：①瓶颈顶 ②定义放宽 ③回到新高 ④小的是旗形 ⑤修饰符大 ⑥多空 battle ⑦第三次 ⑧试两次 ⑨加_flow。核心记忆点：放宽定义、看位置、等颈线、量等距、辨三次。")

# ====== 3 总结 ======
heading("三、核心知识点速查", 1)
para("双顶（Double Top / M头）", bold=True)
bullet("前提：此前有上涨趋势；两个高点大致在同一阻力区域（不必等高，相差可接受）。")
bullet("颈线：两次高点之间的回调低点；有效跌破颈线才确认形态。")
bullet("目标：最小跌幅 = 高点 − 颈线，从颈线向下投射。")
bullet("成交量：第二个头的量通常小于第一个头，显示买盘衰竭；跌破颈线时常伴随放量。")
para("双底（Double Bottom / W底）", bold=True)
bullet("前提：此前有下跌趋势；两个低点大致在同一支撑区域（第二个底常略高）。")
bullet("颈线：两个低点之间的反弹高点；有效突破颈线才确认形态。")
bullet("目标：最小涨幅 = 颈线 − 低点，从颈线向上投射。")
bullet("成交量：突破颈线时需放量配合；第二个底部的量通常萎缩。")
para("容易混淆的情形", bold=True)
bullet("趋势中间的小双顶/小双底 = 旗形 / HL-HH，顺势延续，不是主要反转。")
bullet("高位“双底” = 牛旗；低位“双顶”可能是下跌中继的矩形整理。")
bullet("三次测试（三推）比两次测试更可靠；收敛成三角形则方向不确定。")
bullet("突破后的反抽不破颈线，形态仍有效；反抽常被用作二次入场点。")

heading("四、配套文件", 1)
bullet("视频原片：bili_downloads/double_top_bottom.mp4（720p，18.8MB）")
bullet("原始 metadata：_bili_meta.json（含完整33集合集清单）")
bullet("故事板原图：bili_downloads/storyboard_1.jpg、storyboard_2.jpg")
bullet("本笔记截图：bili_downloads/screenshots/*.png（20张，960×540）")
para("注：由于本机没有 ffmpeg 且视频无字幕，截图来自 B 站官方故事板（每5秒一帧），已放大到 960×540；时间戳为近似值。若需要精确到秒的任意帧，可在安装 ffmpeg 后从原片截取。", size=9, italic=True, color=(110,110,110))

doc.save(OUT)
print("SAVED", OUT, os.path.getsize(OUT))
