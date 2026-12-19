"""Web slides: turn one conversation (one file in logs/) into animated HTML slides. / 网页简报：把一次对话（logs/ 里的一个文件）做成有动效的 HTML 投影片。

Open in a browser; → / space for next, ← for back. The whole deck is one standalone .html file, / 用浏览器打开，按 → / 空白键翻页，← 返回。整个简报是一个独立的 .html 文件，
needing no network and no packages (CSS animation + a little JavaScript). / 不需要网络、不需要任何套件（CSS 动画 + 一小段 JavaScript）。

Division of work (same principle as 4b and the summary report: the model never re-copies numbers): / 分工（同 4b、总结报告的原则：数字不让模型重新抄）：
- Model: title, highlights, which numbers to enlarge, which stock to chart, which events to mark / - 模型：标题、重点、挑出要放大的数字、要画哪只股票、要标的事件
- Code: check the model's numbers really are in the data; call the price tool again for daily prices to chart; / - 程序：检查模型挑的数字确实在数据里；重新调用股价工具拿每日价格画图；
        copy the data table, sources and limitations straight from the log / 数据表、来源、限制直接从记录里搬

Usage: / 用法：
    path = make_slides("logs/2026-11-26_161153.jsonl")   # -> reports/2026-11-26_161153_简报.html
"""
import html
import re
from pathlib import Path

from llm import call_model
from planner import parse_json
from export_language import needs_translation
from report import (
    EXPORT_LANGUAGE_RULE, REPORT_DIR, collect, conversation_text, exportable_records, fallback_points, read_log_records,
)
from tools.stocks import get_stock_price
from validation import validate_args

ROWS_PER_PAGE = 8
BIG_MOVE_PCT = 10  # Single-day moves above this percentage are marked on the chart automatically / 单日涨跌超过这个百分比，图上自动标出来

SLIDES_PROMPT = """你是金融研究助手，要把下面这段对话做成一份简报。只输出 JSON：
{
  "title": "简报标题（15 字以内）",
  "points": ["3～5 条重点，每条不超过 25 个字，只讲一件事"],
  "highlights": [{"label": "数字卡标题（8 字以内）", "value": "照抄下面数据里的数值"}],
  "chart": {"ticker": "股票代码", "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"},
  "events": [{"date": "YYYY-MM-DD", "label": "事件（6 字以内）"}]
}
规则：
- 只根据下面的内容写，不要加入新的数字或事实。
- highlights 最多 3 个，value 必须从下面数据的数值里照抄，不要自己改写或计算。
- chart：对话里有讨论某只美股的走势才填，日期范围要和对话一致；没有就填 null。
- events：最多 4 个，日期必须是下面内容里出现过的；没有就给空列表。
- 重点要短，像社交媒体资讯图上的一句话；数字最多放一个。
- 不提供投资建议。

对话内容：
"""


# ========== 1. Have the model give the deck skeleton, then code checks it item by item / 让模型给简报的骨架，程序再逐项检查 ==========
def check_plan(obj, data):
    """Check the model's skeleton; drop any invalid part instead of failing the whole deck."""  # 检查模型给的骨架；不合格的部分直接拿掉，不让整份简报失败。
    if not (isinstance(obj, dict) and isinstance(obj.get("title"), str)
            and isinstance(obj.get("points"), list) and obj["points"]
            and all(isinstance(p, str) for p in obj["points"])):
        return None

    all_values = [str(d.get("value", "")) for d in data]
    all_dates = " ".join(str(d.get("date", "")) + " " + str(d.get("value", "")) for d in data)

    # Number cards: value must really appear in some data item (stops the model inventing numbers) / 数字卡：value 必须真的出现在某一笔数据里（防止模型自己编数字）
    highlights = []
    for h in obj.get("highlights") or []:
        if (isinstance(h, dict) and isinstance(h.get("label"), str) and isinstance(h.get("value"), str)
                and h["value"].strip() and any(h["value"].strip() in v for v in all_values)):
            highlights.append({"label": h["label"], "value": h["value"].strip()})

    # Chart: arguments checked with 4a's validate_args, the same rules as model tool calls / 图表：参数用 4a 的 validate_args 检查，和模型调用工具时同一套规则
    chart = obj.get("chart")
    if not (isinstance(chart, dict) and not validate_args("get_stock_price", chart)
            and chart.get("start_date") and chart.get("end_date")):
        chart = None

    # Events: the date must appear in the conversation / 事件：日期必须在对话内容里出现过
    events = []
    for e in obj.get("events") or []:
        if (isinstance(e, dict) and isinstance(e.get("label"), str)
                and isinstance(e.get("date"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["date"])
                and (e["date"] in all_dates or e["date"][5:] in all_dates)):
            events.append({"date": e["date"], "label": e["label"]})

    return {"title": obj["title"], "points": obj["points"], "highlights": highlights[:3],
            "chart": chart, "events": events[:4]}


def make_plan(records, data, lang="zh"):
    # 返回 (骨架, 是否由模型产生)。模型失败就用每题结论，没有数字卡和图表。
    """Returns (skeleton, whether the model produced it). If the model fails, use each question's conclusion, with no number cards or chart."""
    try:
        reply = call_model(
            [{"role": "user", "content": SLIDES_PROMPT + conversation_text(records) + "\n\n" + EXPORT_LANGUAGE_RULE[lang]}],
            response_format={"type": "json_object"},
        )
        plan = check_plan(parse_json(reply["choices"][0]["message"]["content"]), data)
        if plan:
            prose = [plan["title"], *plan["points"]]
            prose.extend(row["label"] for row in plan["highlights"])
            prose.extend(row["label"] for row in plan["events"])
            if not any(needs_translation(text, lang) for text in prose):
                return plan, True
        print("  ⚠ 简报骨架格式不对，改用每题的结论")
    except Exception as e:
        print(f"  ⚠ 生成简报骨架失败，改用每题的结论: {e}")
    fb = fallback_points(records, lang)
    return {"title": fb["title"], "points": fb["points"], "highlights": [], "chart": None, "events": []}, False


def fetch_prices(chart):
    # 程序自己调用股价工具（不经过模型），拿每日收盘价画图；失败就不画。
    """Code calls the price tool itself (not via the model) for daily closes to chart; skip the chart on failure."""
    if not chart:
        return None
    try:
        result = get_stock_price(chart["ticker"], chart["start_date"], chart["end_date"])
        return result if len(result["prices"]) >= 2 else None
    except Exception as e:
        print(f"  ⚠ 拿不到股价，简报不放图表: {e}")
        return None


# ========== 2. Charting: Python computes coordinates and outputs SVG / 画图：Python 算好坐标，输出 SVG ==========
def chart_svg(result, events):
    prices = result["prices"]
    closes = [p["close"] for p in prices]
    lo, hi = min(closes), max(closes)
    pad = (hi - lo) * 0.12 or 1
    lo, hi = lo - pad, hi + pad
    W, H, L, R, T, B = 900, 380, 60, 20, 30, 40

    def x(i):
        return L + (W - L - R) * i / (len(prices) - 1)

    def y(v):
        return T + (H - T - B) * (hi - v) / (hi - lo)

    parts = []
    for k in range(5):  # Horizontal grid lines + price ticks / 横向格线 + 价格刻度
        v = lo + (hi - lo) * k / 4
        parts.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                     f'<text class="axis" x="{L - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v:.0f}</text>')

    index = {p["date"]: i for i, p in enumerate(prices)}
    for n, e in enumerate(events):  # Events: dashed line + label / 事件：虚线 + 文字
        i = index.get(e["date"])
        if i is None:
            continue
        ty = T + 14 + (n % 2) * 18
        parts.append(f'<g class="event" style="--d:{1.6 + n * 0.25:.2f}s">'
                     f'<line x1="{x(i):.1f}" x2="{x(i):.1f}" y1="{T}" y2="{H - B}"/>'
                     f'<text x="{x(i) + 5:.1f}" y="{ty}">{html.escape(e["label"])}</text></g>')

    points = " ".join(f"{x(i):.1f},{y(c):.1f}" for i, c in enumerate(closes))
    parts.append(f'<polyline class="area" points="{L},{H - B} {points} {x(len(closes) - 1):.1f},{H - B}"/>')
    parts.append(f'<polyline class="line" pathLength="1" points="{points}"/>')

    n = 0
    for i in range(1, len(prices)):  # Big single-day moves: marked automatically / 单日大涨大跌：自动标点
        pct = (closes[i] / closes[i - 1] - 1) * 100
        if abs(pct) >= BIG_MOVE_PCT:
            cls = "up" if pct > 0 else "down"
            dy = -12 if pct > 0 else 22
            parts.append(f'<g class="dot {cls}" style="--d:{1.8 + n * 0.2:.2f}s">'
                         f'<circle cx="{x(i):.1f}" cy="{y(closes[i]):.1f}" r="9"/>'
                         f'<text x="{x(i):.1f}" y="{y(closes[i]) + dy:.1f}" text-anchor="middle">{pct:+.1f}%</text></g>')
            n += 1

    first, last = prices[0]["date"], prices[-1]["date"]
    parts.append(f'<text class="axis" x="{L}" y="{H - 12}">{first}</text>'
                 f'<text class="axis" x="{W - R}" y="{H - 12}" text-anchor="end">{last}</text>')
    return f'<svg viewBox="0 0 {W} {H}" class="chart">{"".join(parts)}</svg>'


# ========== 3. Build each slide / 组成每一页 ==========
def esc(text):
    return html.escape(str(text))


def count_up(value):
    """Wrap the first number in the value in an animated <span>; leave the rest of the text as-is."""  # 把数值里的第一个数字包成会跳动的 <span>，其余文字照原样。
    m = re.search(r"[-+]?\d[\d,]*(?:\.\d+)?", value)
    if not m:
        return esc(value)
    num = m.group()
    decimals = len(num.split(".")[1]) if "." in num else 0
    target = num.replace(",", "")
    return (esc(value[:m.start()])
            + f'<span class="num" data-to="{target}" data-dec="{decimals}" data-comma="{int("," in num)}">{esc(num)}</span>'
            + esc(value[m.end():]))


def tone(value):
    v = value.strip()
    if v.startswith("-") or v.startswith("−"):
        return " down"
    if v.startswith("+"):
        return " up"
    return ""


THEMES = [  # Each slide cycles through a colour set: (background, main, accent, circle colours) / 每页轮流换一组颜色：(背景, 主色, 强调色, 圆圈颜色们)
    ("#FFE66D", "#2B2D42", "#FF6B6B", ["#FF6B6B", "#4ECDC4", "#FFFFFF"]),
    ("#C7F9CC", "#22577A", "#FF7F51", ["#57CC99", "#FFD166", "#FF7F51"]),
    ("#FFD6E0", "#5A189A", "#FF006E", ["#FF8FAB", "#9D4EDD", "#FFE66D"]),
    ("#CDEBFF", "#1D3557", "#F77F00", ["#4CC9F0", "#FFB703", "#F72585"]),
    ("#FFE5B4", "#6A040F", "#E85D04", ["#FFBA08", "#F48C06", "#90E0EF"]),
    ("#E0C3FC", "#3C096C", "#06D6A0", ["#C77DFF", "#06D6A0", "#FFD60A"]),
]
CIRCLES = [  # Decorative circle positions: (left%, top%, size in vmin, style) / 装饰圆圈的位置：(left%, top%, 大小vmin, 样式)
    [(-6, -10, 34, "fill"), (82, 62, 40, "ring"), (88, 8, 10, "fill"), (8, 80, 6, "dots")],
    [(85, -12, 30, "ring"), (-8, 70, 36, "fill"), (70, 82, 8, "fill"), (4, 10, 7, "dots")],
    [(78, 70, 36, "fill"), (-10, -8, 26, "ring"), (40, 88, 9, "fill"), (90, 20, 6, "dots")],
]


def decor(n):
    """Background decoration for slide n: a few coloured circles, hollow rings and dots."""  # 第 n 页的背景装饰：几个彩色圆圈、空心圆环、点点。
    bg, ink, accent, colors = THEMES[n % len(THEMES)]
    shapes = []
    for k, (left, top, size, kind) in enumerate(CIRCLES[n % len(CIRCLES)]):
        c = colors[k % len(colors)]
        shapes.append(f'<i class="blob {kind}" style="left:{left}%;top:{top}%;--s:{size}vmin;--c:{c};--f:{6 + k * 2}s"></i>')
    style = f'--bg:{bg};--ink:{ink};--accent:{accent}'
    return style, "".join(shapes)


def section(n, inner, extra=""):
    style, shapes = decor(n)
    return f'<section class="slide {extra}" style="{style}">{shapes}<div class="content">{inner}</div></section>'


def title_block(tag, title, delay=0):
    return (f'<div class="tag rise" style="--d:{delay:.2f}s">{esc(tag)}</div>'
            f'<h2 class="rise" style="--d:{delay + 0.12:.2f}s">{esc(title)}</h2>')


SLIDE_LABELS = {
    "zh": {
        "brand": "金融研究 Agent", "count": "共 {count} 题", "highlights": ("一眼看懂", "关键数字"),
        "points": ("重点整理", "这次聊了什么"), "timeline": ("时间轴", "发生了什么"),
        "chart": "走势图", "chart_title": "{ticker} 每日收盘价（{currency}）", "close": "收盘价",
        "chart_note": "圆点 = 单日涨跌超过 {threshold}%", "question": "第 {number} 题",
        "data_page": "数据 {number}/{total}", "data": "来自工具的原始数字",
        "notes": ("备注", "来源与限制"), "links": "来源连结", "limitations": "数据限制",
        "disclaimer": "以上为资料整理，不构成投资建议。", "navigation": "← → 翻页",
    },
    "en": {
        "brand": "Financial Research Agent", "count": "Questions: {count}",
        "highlights": ("At a glance", "Key figures"), "points": ("Summary", "Key takeaways"),
        "timeline": ("Timeline", "What happened"), "chart": "Price chart",
        "chart_title": "{ticker} daily closing prices ({currency})", "close": "Closing price",
        "chart_note": "Dots mark daily moves above {threshold}%", "question": "Question {number}",
        "data_page": "Data {number}/{total}", "data": "Original figures from tools",
        "notes": ("Notes", "Sources and limitations"), "links": "Source links", "limitations": "Data limitations",
        "disclaimer": "This material is for information only and is not investment advice.", "navigation": "← → Navigate",
    },
}


def build_slides(records, plan, prices, lang="zh"):
    labels = SLIDE_LABELS[lang]
    data, links, limitations = collect(records)
    date = records[0].get("time", "")[:10]
    pages = []  # Each slide: (extra class, content HTML) / 每一页：(额外的 class, 内容 HTML)

    # Cover / 封面
    count = labels["count"].format(count=len(records))
    pages.append(("cover",
        f'<div class="sticker rise" style="--d:.1s">{labels["brand"]}</div>'
        f'<h1 class="rise" style="--d:.25s">{esc(plan["title"])}</h1>'
        '<div class="squiggle rise" style="--d:.5s"></div>'
        f'<div class="meta rise" style="--d:.65s"><span>{esc(date)}</span><span>{count}</span>'
        '<span>SEC · FRED · Twelve Data</span></div>'))

    # Big number cards (values already checked, always in the data table) / 大数字卡（数值已经检查过，一定在数据表里）
    if plan["highlights"]:
        cards = "".join(
            f'<div class="big rise{tone(h["value"])}" style="--d:{0.25 + i * 0.18:.2f}s;--r:{(-3, 2, -1)[i % 3]}deg">'
            f'<div class="label">{esc(h["label"])}</div><div class="value">{count_up(h["value"])}</div></div>'
            for i, h in enumerate(plan["highlights"]))
        pages.append(("", title_block(*labels["highlights"]) + f'<div class="bigs">{cards}</div>'))

    # Highlights: coloured numbered cards / 重点：彩色编号卡片
    items = "".join(
        f'<div class="point rise" style="--d:{0.3 + i * 0.15:.2f}s"><b>{i}</b><span>{esc(p)}</span></div>'
        for i, p in enumerate(plan["points"], 1))
    pages.append(("", title_block(*labels["points"]) + f'<div class="points">{items}</div>'))

    # Timeline: events the model picked (dates already checked) / 时间轴：模型挑的事件（日期已经检查过）
    if plan["events"]:
        evs = sorted(plan["events"], key=lambda e: e["date"])
        nodes = "".join(
            f'<div class="node rise" style="--d:{0.5 + i * 0.25:.2f}s"><div class="dot"></div>'
            f'<div class="date">{esc(e["date"][5:])}</div><div class="what">{esc(e["label"])}</div></div>'
            for i, e in enumerate(evs))
        pages.append(("", title_block(*labels["timeline"]) + f'<div class="timeline"><div class="track"></div>{nodes}</div>'))

    # Price chart / 股价图
    if prices:
        s = prices["summary"]
        chart_title = labels["chart_title"].format(ticker=prices["ticker"], currency=prices.get("currency") or "USD")
        chart_note = labels["chart_note"].format(threshold=BIG_MOVE_PCT)
        pages.append(("",
            title_block(labels["chart"], chart_title)
            + f'<div class="chartbox rise" style="--d:.2s">{chart_svg(prices, plan["events"])}</div>'
            f'<div class="foot rise" style="--d:2.2s">{s["start_date"]} {s["start_close"]} → {s["end_date"]} {s["end_close"]}'
            f'（{s["change_pct"]:+.2f}%）· Twelve Data · {chart_note}</div>'))

    # One slide per question: chat bubbles / 每题一页：对话气泡
    for i, r in enumerate(records, 1):
        a = r["answer"]
        text = a.get("answer", "") if isinstance(a, dict) else str(a)
        question_label = labels["question"].format(number=i)
        pages.append(("",
            f'<div class="tag rise">{question_label}</div><div class="chat">'
            f'<div class="bubble me rise" style="--d:.2s">{esc(r["question"])}</div>'
            f'<div class="bubble bot rise" style="--d:.7s"><div class="who">Agent</div>{esc(text)}</div></div>'))

    # Data table: each row is a small card / 数据表：每一行是一张小卡片
    chunks = [data[k:k + ROWS_PER_PAGE] for k in range(0, len(data), ROWS_PER_PAGE)]
    for n, chunk in enumerate(chunks, 1):
        rows = "".join(
            f'<div class="row rise" style="--d:{0.15 + j * 0.07:.2f}s"><div class="item">{esc(d.get("item"))}</div>'
            f'<div class="val">{esc(d.get("value"))}</div><div class="when">{esc(d.get("date"))}</div>'
            f'<div class="src">{esc(d.get("source"))}</div></div>'
            for j, d in enumerate(chunk))
        label = labels["data_page"].format(number=n, total=len(chunks))
        pages.append(("", title_block(label, labels["data"]) + f'<div class="rows">{rows}</div>'))

    # Sources + limitations: combined on the last slide, small print / 来源 + 限制：合成最后一页，小字
    src = "".join(
        f'<li>{esc(item)}<br>'
        + (f'<a href="{esc(url)}" target="_blank">{esc(url)}</a>' if url.startswith(("https://", "http://")) else esc(url))
        + '</li>' for item, _, url in links)
    lim = "".join(f'<li>{esc(x)}</li>' for x in limitations)
    pages.append(("",
        title_block(*labels["notes"])
        + '<div class="notes">'
        + (f'<div class="note rise" style="--d:.2s"><h3>{labels["links"]}</h3><ul>{src}</ul></div>' if src else "")
        + (f'<div class="note rise" style="--d:.35s"><h3>{labels["limitations"]}</h3><ul>{lim}</ul></div>' if lim else "")
        + f'</div><div class="foot rise" style="--d:.6s">{labels["disclaimer"]}</div>'))

    return [section(n, inner, extra) for n, (extra, inner) in enumerate(pages)]


# ========== 4. HTML shell / HTML 外壳 ==========
# Fonts load from Google Fonts (needs network); offline it falls back to the local Microsoft YaHei / 字体从 Google Fonts 载入（要网络）；没网络时自动退回电脑上的微软雅黑
PAGE = """<!DOCTYPE html>
<html lang="__LANG__"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=ZCOOL+KuaiLe&family=Noto+Sans+SC:wght@400;700;900&family=Poppins:wght@600;800&display=swap" rel="stylesheet">
<style>
:root{--fun:"ZCOOL KuaiLe","Microsoft YaHei",sans-serif;--body:"Noto Sans SC","Microsoft YaHei","PingFang SC",sans-serif;--num:"Poppins","Arial Black",sans-serif;--red:#EF233C;--green:#06A77D}
*{box-sizing:border-box}html,body{margin:0;height:100%;overflow:hidden;background:#222;font-family:var(--body)}
.slide{position:absolute;inset:0;background-color:var(--bg);color:var(--ink);overflow:hidden;opacity:0;pointer-events:none;
transform:scale(1.04);transition:opacity .6s ease,transform .8s cubic-bezier(.2,.8,.2,1);
background-image:radial-gradient(rgba(0,0,0,.07) 1.5px,transparent 1.5px);background-size:26px 26px}
.slide.active{opacity:1;pointer-events:auto;transform:none}.slide.past{transform:scale(.96)}
.content{position:relative;z-index:2;height:100%;padding:8vh 8vw;display:flex;flex-direction:column;justify-content:center}
.blob{position:absolute;width:var(--s);height:var(--s);border-radius:50%;z-index:1;animation:float var(--f) ease-in-out infinite alternate}
.blob.fill{background:var(--c);opacity:.85}.blob.ring{border:2.2vmin solid var(--c);opacity:.7}
.blob.dots{background:radial-gradient(var(--c) 30%,transparent 32%);background-size:25% 25%;width:calc(var(--s)*2);height:calc(var(--s)*2);border-radius:0;opacity:.9}
@keyframes float{to{transform:translate(2vmin,-3vmin) rotate(20deg)}}
.rise{opacity:0;transform:translateY(30px) scale(.95)}
.active .rise{animation:rise .7s cubic-bezier(.34,1.56,.64,1) forwards;animation-delay:var(--d,0s)}
@keyframes rise{to{opacity:1;transform:rotate(var(--r,0deg))}}
h1{font-family:var(--fun);font-size:clamp(40px,7.5vw,110px);line-height:1.1;margin:.15em 0;font-weight:400;text-shadow:5px 5px 0 var(--accent)}
h2{font-family:var(--fun);font-size:clamp(28px,4.2vw,60px);margin:.1em 0 .6em;font-weight:400}
h3{font-family:var(--fun);font-weight:400;font-size:clamp(18px,1.8vw,26px);margin:0 0 .5em}
.tag,.sticker{display:inline-block;align-self:flex-start;background:var(--ink);color:var(--bg);font-weight:700;border-radius:99px;
padding:.35em 1.1em;font-size:clamp(13px,1.3vw,19px);letter-spacing:.05em}
.sticker{background:var(--accent);color:#fff;--r:-3deg}
.squiggle{width:220px;height:14px;border-radius:99px;background:repeating-linear-gradient(90deg,var(--ink) 0 28px,transparent 28px 40px)}
.meta{display:flex;gap:12px;flex-wrap:wrap;margin-top:1.4em}.meta span{background:#fff;border:3px solid var(--ink);border-radius:99px;padding:.3em 1em;font-weight:700;font-size:clamp(13px,1.3vw,18px)}
.bigs{display:flex;gap:3vw;flex-wrap:wrap}
.big{flex:1;min-width:200px;background:#fff;border:4px solid var(--ink);border-radius:28px;padding:3.5vh 2vw;box-shadow:10px 10px 0 var(--ink)}
.big .label{font-weight:700;font-size:clamp(14px,1.5vw,22px);opacity:.75}
.big .value{font-family:var(--num);font-weight:800;font-size:clamp(34px,5vw,76px);line-height:1.15;margin-top:.15em;font-variant-numeric:tabular-nums}
.big.down{background:#FFE3E3}.big.down .value{color:var(--red)}.big.up{background:#D8F3DC}.big.up .value{color:var(--green)}
.points{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:2.2vh 2vw}
.point{display:flex;gap:1em;align-items:center;background:#fff;border:3px solid var(--ink);border-radius:22px;padding:1.6vh 1.4vw;box-shadow:6px 6px 0 var(--accent);
font-size:clamp(15px,1.55vw,23px);line-height:1.5;font-weight:500}
.point b{flex:none;width:2.2em;height:2.2em;border-radius:50%;background:var(--accent);color:#fff;display:grid;place-items:center;font-family:var(--num);font-size:1.1em}
.timeline{position:relative;display:flex;justify-content:space-between;gap:2vw;padding-top:5vh}
.track{position:absolute;left:0;right:0;top:calc(5vh + 3.2vmin - 4px);height:8px;border-radius:8px;background:var(--ink);transform-origin:left;transform:scaleX(0)}
.active .track{animation:grow 1s .2s cubic-bezier(.2,.8,.2,1) forwards}@keyframes grow{to{transform:scaleX(1)}}
.node{flex:1;text-align:center;position:relative}.node .dot{width:6.4vmin;height:6.4vmin;margin:0 auto 1.6vh;border-radius:50%;background:var(--accent);border:6px solid #fff;box-shadow:0 0 0 4px var(--ink)}
.node:nth-child(odd) .dot{background:#4CC9F0}.node .date{font-family:var(--num);font-weight:800;font-size:clamp(20px,2.6vw,40px)}
.node .what{display:inline-block;margin-top:.5em;background:#fff;border:3px solid var(--ink);border-radius:14px;padding:.4em .9em;font-weight:700;font-size:clamp(14px,1.5vw,22px)}
.chartbox{background:#fff;border:4px solid var(--ink);border-radius:26px;padding:2vh 1.5vw;box-shadow:10px 10px 0 var(--accent);--r:-.6deg}
.chart{width:100%;max-height:52vh;display:block}
.chart .grid{stroke:#e8e8e8;stroke-width:2}.chart .axis{fill:#777;font-size:15px;font-family:var(--num)}
.chart .line{fill:none;stroke:var(--ink);stroke-width:5;stroke-linejoin:round;stroke-linecap:round;stroke-dasharray:1;stroke-dashoffset:1}
.active .chart .line{animation:draw 2s .6s ease-in-out forwards}@keyframes draw{to{stroke-dashoffset:0}}
.chart .area{fill:var(--accent);opacity:0}.active .chart .area{animation:fade .8s 2.3s forwards}@keyframes fade{to{opacity:.18}}
.chart .event,.chart .dot{opacity:0}.active .chart .event,.active .chart .dot{animation:pop .5s var(--d) cubic-bezier(.34,1.56,.64,1) forwards}
@keyframes pop{from{opacity:0;transform:scale(.3)}to{opacity:1;transform:none}}
.chart .dot{transform-box:fill-box;transform-origin:center}
.chart .event line{stroke:#F77F00;stroke-width:2.5;stroke-dasharray:8 6}.chart .event text{fill:#9a4a00;font-size:17px;font-weight:700}
.chart .dot circle{stroke:#fff;stroke-width:3}.chart .dot text{font-size:18px;font-weight:800;font-family:var(--num)}
.chart .down circle{fill:var(--red)}.chart .down text{fill:var(--red)}.chart .up circle{fill:var(--green)}.chart .up text{fill:var(--green)}
.chat{display:flex;flex-direction:column;gap:3vh;margin-top:3vh}
.bubble{max-width:78%;border:4px solid var(--ink);border-radius:28px;padding:2.2vh 2vw;font-size:clamp(15px,1.7vw,25px);line-height:1.65}
.bubble.me{align-self:flex-end;background:var(--ink);color:#fff;font-family:var(--fun);font-size:clamp(20px,2.4vw,36px);border-bottom-right-radius:6px}
.bubble.bot{align-self:flex-start;background:#fff;border-bottom-left-radius:6px;box-shadow:8px 8px 0 var(--accent)}
.who{display:inline-block;background:var(--accent);color:#fff;border-radius:99px;padding:.1em .8em;font-size:.7em;font-weight:700;margin-bottom:.5em}
.rows{display:flex;flex-direction:column;gap:1.1vh}
.row{display:grid;grid-template-columns:2.2fr 2.4fr 1.3fr .9fr;gap:1vw;align-items:center;background:#fff;border:3px solid var(--ink);border-radius:16px;padding:1vh 1.2vw;
font-size:clamp(12px,1.2vw,17px);line-height:1.4}
.row:nth-child(even){background:#FFF8E7}.row .item{font-weight:700}
.row .val{font-family:var(--num);font-weight:600;max-height:4.2em;overflow:hidden}.row .when{opacity:.7}
.row .src{justify-self:start;background:var(--ink);color:var(--bg);border-radius:99px;padding:.15em .8em;font-weight:700;font-size:.85em;white-space:nowrap}
.notes{display:grid;grid-template-columns:1fr 1fr;gap:2vw;min-height:0}
.note{background:#fff;border:3px solid var(--ink);border-radius:22px;padding:2vh 1.5vw;max-height:58vh;overflow:auto;font-size:clamp(11px,1.05vw,15px);line-height:1.55}
.note ul{margin:0;padding-left:1.2em}.note li{margin-bottom:.5em}a{color:#1d4ed8;word-break:break-all}
.foot{margin-top:2.4vh;font-weight:700;opacity:.75;font-size:clamp(12px,1.15vw,16px)}
.bar{position:fixed;left:0;bottom:0;height:8px;background:linear-gradient(90deg,#FF6B6B,#FFD166,#06D6A0,#4CC9F0,#9D4EDD);transition:width .5s;z-index:9}
.pg{position:fixed;right:2vw;bottom:2vh;z-index:9;background:#fff;border:3px solid #222;border-radius:99px;padding:.2em .9em;font-family:var(--num);font-weight:800;font-size:14px}
.hint{position:fixed;left:2vw;bottom:2vh;z-index:9;color:#222;font-size:13px;font-weight:700;opacity:.6}
</style></head><body>
<div class="deck">__SLIDES__</div>
<div class="bar"></div><div class="pg"></div><div class="hint">__NAVIGATION__</div>
<script>
const slides=[...document.querySelectorAll('.slide')];let cur=0;
document.querySelectorAll('.num').forEach(el=>{el.dataset.plus=el.textContent.trim().startsWith('+')?'1':'0'});
function countUp(el){const to=parseFloat(el.dataset.to),dec=+el.dataset.dec,comma=el.dataset.comma==='1',plus=el.dataset.plus==='1',t0=performance.now(),dur=1200;
 function f(t){const k=Math.min((t-t0)/dur,1),e=1-Math.pow(1-k,3);let s=(to*e).toFixed(dec);
  if(comma){const p=s.split('.');p[0]=p[0].replace(/\\B(?=(\\d{3})+(?!\\d))/g,',');s=p.join('.')}
  el.textContent=(plus?'+':'')+s;if(k<1)requestAnimationFrame(f)}
 requestAnimationFrame(f)}
function show(n){cur=Math.max(0,Math.min(slides.length-1,n));
 slides.forEach((s,i)=>{s.classList.toggle('active',i===cur);s.classList.toggle('past',i<cur)});
 slides[cur].querySelectorAll('.num').forEach(el=>setTimeout(()=>countUp(el),400));
 document.querySelector('.bar').style.width=((cur+1)/slides.length*100)+'%';
 document.querySelector('.pg').textContent=(cur+1)+' / '+slides.length}
document.addEventListener('keydown',e=>{if(['ArrowRight','PageDown',' ','Enter'].includes(e.key)){e.preventDefault();show(cur+1)}
 if(['ArrowLeft','PageUp','Backspace'].includes(e.key)){e.preventDefault();show(cur-1)}
 if(e.key==='Home')show(0);if(e.key==='End')show(slides.length-1)});
document.addEventListener('click',e=>{if(e.target.closest('a,.note'))return;show(cur+(e.clientX>innerWidth/3?1:-1))});
show(0);
</script></body></html>
"""


def render_html(records, plan, prices, lang="zh"):
    slides = build_slides(records, plan, prices, lang)
    return (
        PAGE.replace("__LANG__", lang)
        .replace("__NAVIGATION__", SLIDE_LABELS[lang]["navigation"])
        .replace("__TITLE__", esc(plan["title"]))
        .replace("__SLIDES__", "\n".join(slides))
    )


# ========== 5. Entry point / 入口 ==========
def make_slides(log_path, report_dir=REPORT_DIR):
    """Generate an HTML deck from a saved conversation."""  # 从已保存的对话生成网页简报
    log_path = Path(log_path)
    out = Path(report_dir) / f"{log_path.stem}_简报.html"
    return make_slides_from_records(read_log_records(log_path), out)


def make_slides_from_records(records, output_path, *, lang="zh"):
    """Write an HTML deck from conversation records, if there are usable turns."""  # 有可用问答时，从对话记录生成网页简报
    records = exportable_records(records)
    if not records:
        return None

    data, _, _ = collect(records)
    plan, _ = make_plan(records, data, lang=lang)
    prices = fetch_prices(plan["chart"])

    out = Path(output_path)
    out.parent.mkdir(exist_ok=True)
    out.write_text(render_html(records, plan, prices, lang=lang), encoding="utf-8")
    return out


if __name__ == "__main__":
    # Standalone: python src/slides.py logs/2026-11-26_161153.jsonl / 单独用：python src/slides.py logs/2026-11-26_161153.jsonl
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        print("用法：python src/slides.py logs/xxx.jsonl")
        sys.exit(1)
    out = make_slides(sys.argv[1])
    print(f"已生成简报：{out}" if out else "这份记录没有成功的问答，没有东西可以做简报。")
