"""Read the text of an SEC filing (first version: main document only, no exhibits). / 读取 SEC 文件的文字内容（第一版：只读主文件，不读附件）。

Steps: / 流程：
1. Check the link is an SEC filing (only under www.sec.gov/Archives/edgar/data/) / 1. 检查连结是不是 SEC 的文件（只允许 www.sec.gov/Archives/edgar/data/ 底下的）
2. Download the page (with the User-Agent SEC requires) / 2. 下载网页（带上 SEC 要求的 User-Agent）
3. Strip HTML tags with Python's built-in html.parser to get plain text / 3. 用 Python 自带的 html.parser 去掉 HTML 标签，变成纯文字
4. Truncate if too long, and tell the model how much is left and where the next part starts (offset) / 4. 太长就截断，并告诉模型还有多少没读、下一段从哪里开始（offset）
"""
import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlparse

import requests

from config import SEC_USER_AGENT
from .sec import sec_status_error

ALLOWED_HOST = "www.sec.gov"
ALLOWED_PATH_PREFIX = "/Archives/edgar/data/"

DEFAULT_MAX_CHARS = 8000
# Max characters per page. Must be well below agent.py's MAX_TOOL_RESULT_CHARS (20,000): / 一页最多几个字。要比 agent.py 的 MAX_TOOL_RESULT_CHARS（20,000）小一截：
# wrapping in JSON escapes newlines and quotes, adding characters, plus fields like url. / 包装成 JSON 时换行、引号会被转义，字数会变多，再加上 url 等栏位。
# Leave 5,000 characters of room so the page isn't cut by the global cap (which would also lose next_offset)
# 留 5,000 字的空间，整页才不会被全局上限剪掉（剪掉会连 next_offset 一起不见）
MAX_PAGE_CHARS = 15000

# Content inside these tags isn't for people; skip it entirely / 这些标签里的东西不是给人看的，整段跳过
# ix:header is hidden inline-XBRL machine data; 8-K main documents often start with a big block of it
# ix:header 是 inline XBRL 隐藏的机器数据，8-K 主文件开头常常有一大段
SKIP_TAGS = {"script", "style", "head", "ix:header"}

# These tags mean a new paragraph; add a newline when converting, or the whole document becomes one line / 这些标签代表"换段"，转成文字时要换行，不然整份文件会挤成一行
BLOCK_TAGS = {
    "p", "div", "br", "tr", "li", "table",
    "h1", "h2", "h3", "h4", "h5", "h6", "title",
}


class TextExtractor(HTMLParser):
    """Turn HTML into plain text: skip tags that shouldn't be read, add newlines at paragraph breaks."""  # 把 HTML 变成纯文字：跳过不该看的标签，在换段的地方加换行。

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_depth = 0  # How many "skip" tags deep we are / 目前在几层"要跳过的标签"里面

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip_depth += 1
        # Add a space between table cells so numbers don't stick together / 表格里的格子之间加空格，数字才不会黏在一起
        if tag in ("td", "th"):
            self.parts.append(" ")
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.skip_depth == 0:
            self.parts.append(data)

    def text(self):
        return "".join(self.parts)


def html_to_text(html):
    """HTML -> clean plain text."""  # HTML → 干净的纯文字。
    parser = TextExtractor()
    parser.feed(html)
    text = unescape(parser.text())

    text = text.replace("\xa0", " ")  # SEC filings love non-breaking spaces / SEC 文件很爱用不换行空格
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)  # Collapse runs of blank lines into one / 连续很多空行压成一个
    return text.strip()


def check_sec_url(url):
    """Only read SEC filings, so the model can't pass in other URLs."""  # 只读 SEC 的文件，避免模型把别的网址丢进来。
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != ALLOWED_HOST:
        raise ValueError(f"只能读取 https://{ALLOWED_HOST} 的文件，收到: {url}")
    if not parsed.path.startswith(ALLOWED_PATH_PREFIX):
        raise ValueError(f"只能读取 {ALLOWED_PATH_PREFIX} 底下的公司文件，收到: {url}")
    if not parsed.path.lower().endswith((".htm", ".html", ".txt")):
        raise ValueError(f"目前只支持 .htm / .html / .txt 文件，收到: {url}")


def fetch_text(url):
    if not SEC_USER_AGENT:
        raise RuntimeError("没有设置 SEC_USER_AGENT，SEC 会拒绝请求")
    resp = requests.get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=30)
    if resp.status_code == 404:
        raise RuntimeError("SEC 找不到这份文件，请确认连结是否正确")
    if resp.status_code != 200:
        raise sec_status_error(resp.status_code)
    resp.encoding = resp.encoding or "utf-8"
    return resp.text


def read_filing(url, max_chars=DEFAULT_MAX_CHARS, offset=0):
    """Read the text of one SEC filing. / 读取一份 SEC 文件的文字内容。

    url: the document link from get_company_filings / url：get_company_filings 给的原文连结
    max_chars: max characters to return this time / max_chars：这次最多回传几个字
    offset: character to start from; 0 the first time, then the next_offset returned last time / offset：从第几个字开始读；第一次是 0，要读下一段就用上次回传的 next_offset
    """
    check_sec_url(url)
    if max_chars < 500:
        raise ValueError("max_chars 不能小于 500")
    if max_chars > MAX_PAGE_CHARS:
        raise ValueError(f"max_chars 不能大于 {MAX_PAGE_CHARS}")
    if offset < 0:
        raise ValueError("offset 不能是负数")

    raw = fetch_text(url)
    text = raw if url.lower().endswith(".txt") else html_to_text(raw)

    total = len(text)
    if offset >= total and total > 0:
        raise ValueError(f"offset {offset} 超过文件长度 {total}")

    chunk = text[offset:offset + max_chars]
    end = offset + len(chunk)
    has_more = end < total

    return {
        "url": url,
        "total_chars": total,
        "offset": offset,
        "returned_chars": len(chunk),
        "has_more": has_more,
        # Not finished yet: tell the model where the next part starts / 还没读完时，告诉模型下一段从哪里开始
        "next_offset": end if has_more else None,
        "text": chunk,
    }


# Spec written up front, used directly when wired into the agent / 先写好说明书，之后接进 agent 时直接用
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_filing",
            "description": (
                "读取一份 SEC 文件（例如 8-K）的文字内容，用来知道文件里具体写了什么，"
                "例如 5.02 是哪位高管变动、生效日期。"
                "url 必须是 get_company_filings 返回的原文连结。"
                "目前只读主文件，不读附件（例如业绩新闻稿通常在附件 99.1，读不到）。"
                "文件太长时只回传一部分，has_more 为 true 时可以用 next_offset 再读下一段。"
                "只读跟问题有关的文件（例如问高管变动就只读 5.02），一个问题最多读 5 份。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "SEC 文件的原文连结"},
                    "max_chars": {
                        "type": "integer",
                        "minimum": 500,
                        "maximum": MAX_PAGE_CHARS,
                        "description": f"最多回传几个字，默认 {DEFAULT_MAX_CHARS}",
                    },
                    "offset": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "从第几个字开始读，默认 0；读下一段时填上次的 next_offset",
                    },
                },
                "required": ["url"],
            },
        },
    }
]

TOOL_FUNCTIONS = {"read_filing": read_filing}
