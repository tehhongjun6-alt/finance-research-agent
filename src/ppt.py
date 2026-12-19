"""PPT deck: turn one conversation (one file in logs/) into a .pptx, as lively as the web slides. / PPT 版简报：把一次对话（logs/ 里的一个文件）做成 .pptx，风格跟网页简报一样活泼。

Shares the same skeleton as the web slides (slides.py): / 内容和网页简报（slides.py）共用同一份骨架：
- Title, highlights, number cards, events: slides.make_plan() (from the model, checked by code) / - 标题、重点、数字卡、事件：slides.make_plan()（模型给，程序检查过）
- Stock prices: slides.fetch_prices() (code calls the tool itself) / - 股价：slides.fetch_prices()（程序自己调用工具）
- Data table, sources, limitations: report.collect() (copied straight from the log) / - 数据表、来源、限制：report.collect()（直接从记录搬）
This file only "draws the PPT". / 这里只负责"画成 PPT"。

Animation: PowerPoint's Morph transition between slides. Background circles and titles use the same name on every slide,
动效：每页之间用 PowerPoint 的「平滑（Morph）」切换。背景圆圈和标题在每一页用同一个名字，
so PowerPoint slides, recolours and resizes them on page turn. Older PowerPoint without Morph falls back to Fade.
翻页时 PowerPoint 会让它们滑动、变色、变大小。旧版 PowerPoint 不支持 Morph，会自动退回「淡入淡出」。

Usage: / 用法：
    path = make_ppt("logs/2026-11-26_161153.jsonl")   # -> reports/2026-11-26_161153_简报.pptx
"""
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_MARKER_STYLE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from report import REPORT_DIR, collect, exportable_records, read_log_records
from slides import BIG_MOVE_PCT, ROWS_PER_PAGE, SLIDE_LABELS, THEMES, fetch_prices, make_plan, tone

W, H = Inches(13.333), Inches(7.5)  # 16:9
FONT = "Microsoft YaHei"            # Available on Windows / Office; other computers fall back to another font / Windows / Office 都有；别的电脑没有会自动换字体
NUM_FONT = "Arial Black"            # Bold font for numbers / 粗的数字
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
RED, GREEN = RGBColor(0xEF, 0x23, 0x3C), RGBColor(0x06, 0xA7, 0x7D)

# Background circles: 4 per slide with fixed names (starting with !!); Morph moves same-named circles on page turn
# 背景圆圈：每页 4 个，名字固定（!!开头），Morph 会让同名的圆圈在翻页时移动
CIRCLES = [  # (left, top, diameter) in inches; negative means partly off-screen / (left, top, 直径) 单位英寸；负数代表超出画面一部分
    [(-1.2, -1.5, 4.8), (10.6, 4.4, 4.6), (11.8, 0.5, 1.2), (0.6, 6.0, 0.8)],
    [(10.8, -1.6, 4.2), (-1.5, 4.6, 4.8), (9.0, 6.2, 1.0), (0.5, 0.6, 0.9)],
    [(9.8, 4.6, 4.8), (-1.4, -1.2, 3.8), (5.2, 6.6, 1.1), (12.0, 1.6, 0.8)],
]


def rgb(hex_color):
    return RGBColor.from_string(hex_color.lstrip("#"))


# ========== Helpers: draw shapes, write text / 小工具：画形状、写文字 ==========
def box(slide, left, top, width, height, fill=None, line=None, line_w=3, shape=MSO_SHAPE.ROUNDED_RECTANGLE,
        radius=0.18, name=None):
    s = slide.shapes.add_shape(shape, Inches(left), Inches(top), Inches(width), Inches(height))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(line_w)
    s.shadow.inherit = False
    if name:
        s.name = name
    return s


def card(slide, left, top, width, height, ink, shadow, fill=WHITE, offset=0.12, name=None):
    # 白色圆角卡片 + 右下方一块实心"影子"（社交媒体资讯图常见的贴纸感）。
    """White rounded card + a solid "shadow" offset to the bottom right (the sticker look of social-media infographics)."""
    box(slide, left + offset, top + offset, width, height, fill=shadow)
    return box(slide, left, top, width, height, fill=fill, line=ink, name=name)


def text(shape_or_slide, s, size, color, bold=False, font=FONT, align=PP_ALIGN.LEFT,
         box_args=None, anchor=MSO_ANCHOR.TOP, name=None):
    # 在一个形状里写字；传 box_args=(left, top, width, height) 就新增一个文字框。
    """Write text in a shape; pass box_args=(left, top, width, height) to add a new text box."""
    if box_args is not None:
        l, t, w, h = box_args
        shape = shape_or_slide.shapes.add_textbox(Inches(l), Inches(t), Inches(w), Inches(h))
        if name:
            shape.name = name
    else:
        shape = shape_or_slide
    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", Inches(0.12))
    lines = s if isinstance(s, list) else [s]
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        run = p.add_run()
        run.text = str(line)
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.name = font
        run.font.color.rgb = color
        # Chinese font must be set separately (PowerPoint stores "Latin font" and "East Asian font" apart) / 中文字型要另外指定（PowerPoint 会分开存"西文字体"和"东亚字体"）
        rpr = run._r.get_or_add_rPr()
        ea = rpr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}ea")
        if ea is None:
            ea = etree.SubElement(rpr, "{http://schemas.openxmlformats.org/drawingml/2006/main}ea")
        ea.set("typeface", FONT)
    return shape


def is_cjk(ch):
    return "　" <= ch <= "鿿" or "＀" <= ch <= "￯"


def text_width(s, size):
    # 估计一行字有多宽（英寸）：中文字约 1 个字高，英文数字约 0.6 个。
    """Estimate a line's width in inches: a Chinese char is about 1 font height, Latin letters and digits about 0.6."""
    ems = sum(1.0 if is_cjk(ch) else 0.62 for ch in str(s))
    return ems * size / 72


def pill(slide, left, top, s, fill, color, size=14, name=None):
    """Pill label: width based on text length, no wrapping."""  # 胶囊标签：宽度按文字长度算，不换行。
    width = text_width(s, size) + 0.55
    b = box(slide, left, top, width, 0.45, fill=fill, radius=0.5, name=name)
    text(b, s, size, color, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    b.text_frame.word_wrap = False
    return b


# ========== Base of every slide: background colour + circles + Morph transition / 每一页的底：背景色 + 圆圈 + Morph 切换 ==========
MORPH_XML = (
    '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
    '<mc:Choice xmlns:p159="http://schemas.microsoft.com/office/powerpoint/2015/09/main" Requires="p159">'
    '<p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="slow">'
    '<p159:morph option="byObject"/></p:transition></mc:Choice>'
    '<mc:Fallback><p:transition xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" spd="slow">'
    '<p:fade/></p:transition></mc:Fallback></mc:AlternateContent>'
)


def add_morph(slide):
    # 在投影片 XML 里加上 Morph 切换（python-pptx 没有这个功能，所以直接写 XML）。
    """Add a Morph transition to the slide XML (python-pptx lacks this, so write the XML directly)."""
    sld = slide._element
    clr = sld.find("{http://schemas.openxmlformats.org/presentationml/2006/main}clrMapOvr")
    node = etree.fromstring(MORPH_XML)
    if clr is not None:
        clr.addnext(node)
    else:
        sld.append(node)


def new_slide(prs, n):
    # 新增第 n 页：铺背景色、画 4 个圆圈；返回 (slide, 主色, 强调色, 背景色)。
    """Add slide n: fill the background, draw 4 circles; returns (slide, main colour, accent colour, background colour)."""
    bg, ink, accent, colors = THEMES[n % len(THEMES)]
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # Blank layout / 空白版面
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = rgb(bg)

    for k, (left, top, size) in enumerate(CIRCLES[n % len(CIRCLES)]):
        c = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(left), Inches(top), Inches(size), Inches(size))
        c.name = f"!!circle{k}"
        c.shadow.inherit = False
        if k == 1:  # Draw the second one as a hollow ring / 第二个画成空心圆环
            c.fill.background()
            c.line.color.rgb = rgb(colors[k % len(colors)])
            c.line.width = Pt(14)
        else:
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(colors[k % len(colors)])
            c.line.fill.background()
    add_morph(slide)
    return slide, rgb(ink), rgb(accent), rgb(bg)


def header(slide, tag, title, ink, bg):
    pill(slide, 0.9, 0.7, tag, ink, bg, name="!!tag")
    text(slide, title, 40, ink, bold=True, box_args=(0.8, 1.2, 11.5, 0.9), name="!!title")


# ========== Page types / 各种页面 ==========
def cover(prs, n, plan, records, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    pill(slide, 0.9, 1.9, labels["brand"], ink, bg, size=16, name="!!tag")
    title = plan["title"]
    # Coloured "shadow text": an accent-colour layer first, then the main colour slightly offset on top / 彩色"阴影字"：先放一层强调色，再叠一层主色，错开一点
    text(slide, title, 60, accent, bold=True, box_args=(0.86, 2.56, 11.5, 1.6))
    text(slide, title, 60, ink, bold=True, box_args=(0.8, 2.5, 11.5, 1.6), name="!!title")
    for k in range(5):  # Dashed decoration / 虚线装饰
        box(slide, 0.95 + k * 0.55, 4.25, 0.4, 0.14, fill=ink, radius=0.5)
    date = records[0].get("time", "")[:10]
    x = 0.9
    for s in [date, labels["count"].format(count=len(records)), "SEC · FRED · Twelve Data"]:
        b = pill(slide, x, 4.75, s, WHITE, ink, size=14)
        b.line.color.rgb = ink
        b.line.width = Pt(2.5)
        x += b.width / 914400 + 0.2


def highlights(prs, n, plan, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    header(slide, *labels["highlights"], ink, bg)
    hs = plan["highlights"]
    width = (11.6 - 0.5 * (len(hs) - 1)) / len(hs)
    for i, h in enumerate(hs):
        t = tone(h["value"])
        fill = {" down": RGBColor(0xFF, 0xE3, 0xE3), " up": RGBColor(0xD8, 0xF3, 0xDC)}.get(t, WHITE)
        color = {" down": RED, " up": GREEN}.get(t, ink)
        left = 0.85 + i * (width + 0.5)
        c = card(slide, left, 2.8, width, 2.6, ink, ink, fill=fill, offset=0.16)
        c.rotation = (-2, 1.5, -1)[i % 3]
        text(slide, h["label"], 18, ink, bold=True, box_args=(left + 0.2, 3.05, width - 0.4, 0.5))
        # Scale font size to card width so the number fits on one line (Arial Black is wide, leave extra room)
        # 字号按卡片宽度缩放，保证数字一行放得下（Arial Black 比一般字宽，多留一点）
        size = min(54, int((width - 0.6) * 72 / (text_width(h["value"], 1) * 72 * 1.25)))
        t_box = text(slide, h["value"], size, color, bold=True, font=NUM_FONT,
                     box_args=(left + 0.2, 3.6, width - 0.4, 1.6), anchor=MSO_ANCHOR.MIDDLE)
        t_box.text_frame.word_wrap = False


def points(prs, n, plan, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    header(slide, *labels["points"], ink, bg)
    ps = plan["points"][:6]
    two_cols = len(ps) > 3
    col_w = 5.6 if two_cols else 11.4
    for i, p in enumerate(ps):
        col, row = (i % 2, i // 2) if two_cols else (0, i)
        left, top = 0.85 + col * 6.0, 2.5 + row * 1.45
        card(slide, left, top, col_w, 1.1, ink, accent, offset=0.1)
        dot = box(slide, left + 0.2, top + 0.2, 0.7, 0.7, fill=accent, shape=MSO_SHAPE.OVAL)
        text(dot, str(i + 1), 20, WHITE, bold=True, font=NUM_FONT, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        text(slide, p, 17, ink, box_args=(left + 1.0, top + 0.1, col_w - 1.15, 0.95), anchor=MSO_ANCHOR.MIDDLE)


def timeline(prs, n, plan, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    header(slide, *labels["timeline"], ink, bg)
    evs = sorted(plan["events"], key=lambda e: e["date"])
    box(slide, 0.9, 3.55, 11.5, 0.14, fill=ink, radius=0.5)
    step = 11.5 / len(evs)
    for i, e in enumerate(evs):
        cx = 0.9 + step * (i + 0.5)
        d = box(slide, cx - 0.42, 3.2, 0.84, 0.84, fill=accent if i % 2 else RGBColor(0x4C, 0xC9, 0xF0),
                line=ink, line_w=4, shape=MSO_SHAPE.OVAL)
        d.line.color.rgb = ink
        text(slide, e["date"][5:], 30, ink, bold=True, font=NUM_FONT, align=PP_ALIGN.CENTER,
             box_args=(cx - 1.4, 4.25, 2.8, 0.7))
        b = card(slide, cx - 1.2, 5.05, 2.4, 0.7, ink, accent, offset=0.07)
        text(b, e["label"], 17, ink, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


def chart_page(prs, n, prices, labels):
    # 股价图：用 PowerPoint 原生图表（点开可以改颜色、看数据），大涨大跌的日子标出来。
    """Price chart: native PowerPoint chart (click to recolour or see data), with big up/down days marked."""
    slide, ink, accent, bg = new_slide(prs, n)
    chart_title = labels["chart_title"].format(ticker=prices["ticker"], currency=prices.get("currency") or "USD")
    header(slide, labels["chart"], chart_title, ink, bg)
    card(slide, 0.85, 2.2, 11.6, 4.4, ink, accent, offset=0.15)

    ps = prices["prices"]
    data = CategoryChartData()
    data.categories = [p["date"][5:] for p in ps]
    data.add_series(labels["close"], [p["close"] for p in ps])
    gf = slide.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1.05), Inches(2.35), Inches(11.2), Inches(4.1), data)
    chart = gf.chart
    chart.has_legend = False
    chart.has_title = False
    chart.font.size = Pt(12)
    chart.font.name = FONT
    series = chart.plots[0].series[0]
    series.smooth = False
    series.format.line.color.rgb = ink
    series.format.line.width = Pt(4)
    series.marker.style = XL_MARKER_STYLE.NONE
    chart.value_axis.has_major_gridlines = True
    chart.value_axis.major_gridlines.format.line.color.rgb = RGBColor(0xE6, 0xE6, 0xE6)
    chart.value_axis.format.line.fill.background()
    lo, hi = min(p["close"] for p in ps), max(p["close"] for p in ps)
    chart.value_axis.minimum_scale = round(lo * 0.9, -1)
    chart.value_axis.maximum_scale = round(hi * 1.05, -1) + 10

    closes = [p["close"] for p in ps]
    for i in range(1, len(closes)):  # Big single-day moves: computed by code, marked with a dot and percentage / 单日大涨大跌：程序自己算，标圆点和百分比
        pct = (closes[i] / closes[i - 1] - 1) * 100
        if abs(pct) >= BIG_MOVE_PCT:
            color = GREEN if pct > 0 else RED
            pt = series.points[i]
            pt.marker.style = XL_MARKER_STYLE.CIRCLE
            pt.marker.size = 12
            pt.marker.format.fill.solid()
            pt.marker.format.fill.fore_color.rgb = color
            pt.marker.format.line.color.rgb = WHITE
            dl = pt.data_label
            dl.has_text_frame = True
            dl.text_frame.text = f"{pct:+.1f}%"
            dl.position = XL_LABEL_POSITION.ABOVE if pct > 0 else XL_LABEL_POSITION.BELOW
            run = dl.text_frame.paragraphs[0].runs[0]
            run.font.bold = True
            run.font.size = Pt(14)
            run.font.color.rgb = color

    s = prices["summary"]
    chart_note = labels["chart_note"].format(threshold=BIG_MOVE_PCT)
    text(slide, f'{s["start_date"]} {s["start_close"]} → {s["end_date"]} {s["end_close"]}（{s["change_pct"]:+.2f}%）'
         f' · Twelve Data · {chart_note}', 12, ink, bold=True, box_args=(0.85, 6.8, 11.6, 0.4))


def question(prs, n, i, r, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    pill(slide, 0.9, 0.7, labels["question"].format(number=i), ink, bg, name="!!tag")
    q = r["question"]
    q_w = min(9.0, 1.2 + 0.3 * len(q))
    b = box(slide, 12.4 - q_w, 1.5, q_w, 0.95, fill=ink, radius=0.4)
    text(b, q, 22, WHITE, bold=True, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.RIGHT)
    a = r["answer"]
    ans = a.get("answer", "") if isinstance(a, dict) else str(a)
    size = 22 if len(ans) < 160 else 19 if len(ans) < 260 else 16 if len(ans) < 380 else 13
    card(slide, 0.9, 2.9, 10.0, 3.9, ink, accent, offset=0.13)
    pill(slide, 1.15, 3.1, "Agent", accent, WHITE, size=13)
    text(slide, ans, size, ink, box_args=(1.1, 3.6, 9.6, 3.1))


def data_page(prs, n, rows, k, total, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    header(slide, labels["data_page"].format(number=k, total=total), labels["data"], ink, bg)
    for j, d in enumerate(rows):
        top = 2.25 + j * 0.62
        fill = WHITE if j % 2 == 0 else RGBColor(0xFF, 0xF8, 0xE7)
        box(slide, 0.85, top, 11.6, 0.52, fill=fill, line=ink, line_w=2, radius=0.3)
        text(slide, d.get("item", ""), 12, ink, bold=True, box_args=(0.95, top, 4.6, 0.52), anchor=MSO_ANCHOR.MIDDLE)
        text(slide, d.get("value", ""), 13, ink, bold=True, box_args=(5.55, top, 3.5, 0.52), anchor=MSO_ANCHOR.MIDDLE)
        text(slide, d.get("date", ""), 11, ink, box_args=(9.05, top, 1.9, 0.52), anchor=MSO_ANCHOR.MIDDLE)
        src = box(slide, 10.95, top + 0.09, 1.4, 0.34, fill=ink, radius=0.5)
        text(src, str(d.get("source", ""))[:12], 9, bg, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)


def notes_page(prs, n, links, limitations, labels):
    slide, ink, accent, bg = new_slide(prs, n)
    header(slide, *labels["notes"], ink, bg)
    cols = [(labels["links"], [f"{item}: {url}" for item, _, url in links]), (labels["limitations"], limitations)]
    cols = [c for c in cols if c[1]]
    width = 11.6 if len(cols) == 1 else 5.6
    for i, (title, items) in enumerate(cols):
        left = 0.85 + i * 6.0
        card(slide, left, 2.2, width, 4.5, ink, accent, offset=0.1)
        text(slide, title, 18, ink, bold=True, box_args=(left + 0.15, 2.3, width - 0.3, 0.5))
        body = sum(len(x) for x in items)
        size = 11 if body < 700 else 9 if body < 1200 else 8
        text(slide, [f"• {x}" for x in items], size, ink, box_args=(left + 0.15, 2.8, width - 0.3, 3.8))
    text(slide, labels["disclaimer"], 13, ink, bold=True, box_args=(0.85, 6.85, 11.6, 0.4))


# ========== Putting it together / 组起来 ==========
def build_ppt(records, plan, prices, lang="zh"):
    labels = SLIDE_LABELS[lang]
    data, links, limitations = collect(records)
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H

    n = 0
    cover(prs, n, plan, records, labels)
    if plan["highlights"]:
        n += 1
        highlights(prs, n, plan, labels)
    n += 1
    points(prs, n, plan, labels)
    if plan["events"]:
        n += 1
        timeline(prs, n, plan, labels)
    if prices:
        n += 1
        chart_page(prs, n, prices, labels)
    for i, r in enumerate(records, 1):
        n += 1
        question(prs, n, i, r, labels)
    chunks = [data[k:k + ROWS_PER_PAGE] for k in range(0, len(data), ROWS_PER_PAGE)]
    for k, chunk in enumerate(chunks, 1):
        n += 1
        data_page(prs, n, chunk, k, len(chunks), labels)
    if links or limitations:
        n += 1
        notes_page(prs, n, links, limitations, labels)
    return prs


def make_ppt(log_path, report_dir=REPORT_DIR):
    """Generate a PowerPoint deck from a saved conversation."""  # 从已保存的对话生成PowerPoint 简报
    log_path = Path(log_path)
    out = Path(report_dir) / f"{log_path.stem}_简报.pptx"
    return make_ppt_from_records(read_log_records(log_path), out)


def make_ppt_from_records(records, output_path, *, lang="zh"):
    """Write a PowerPoint deck from conversation records, if there are usable turns."""  # 有可用问答时，从对话记录生成PowerPoint 简报
    records = exportable_records(records)
    if not records:
        return None

    data, _, _ = collect(records)
    plan, _ = make_plan(records, data, lang=lang)
    prices = fetch_prices(plan["chart"])

    out = Path(output_path)
    out.parent.mkdir(exist_ok=True)
    build_ppt(records, plan, prices, lang=lang).save(out)
    return out


if __name__ == "__main__":
    # Standalone: python src/ppt.py logs/2026-11-26_161153.jsonl / 单独用：python src/ppt.py logs/2026-11-26_161153.jsonl
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        print("用法：python src/ppt.py logs/xxx.jsonl")
        sys.exit(1)
    out = make_ppt(sys.argv[1])
    print(f"已生成 PPT：{out}" if out else "这份记录没有成功的问答，没有东西可以做简报。")
