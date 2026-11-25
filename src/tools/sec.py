"""SEC EDGAR 工具：美国上市公司的官方文件。免费，不需要 key，但要设置 SEC_USER_AGENT。

两个工具：
- find_company：股票代码或公司名 → CIK（SEC 给公司的编号）
- get_company_filings：用 CIK 查公司最近交了哪些文件（10-K、10-Q、8-K……）
"""
import requests

from config import SEC_USER_AGENT

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

DEFAULT_FORMS = ["10-K", "10-Q", "8-K"]

# 8-K 的 item 编号代表事件类型，翻译常见的几个，模型才看得懂
EIGHT_K_ITEMS = {
    "1.01": "签订重大协议",
    "1.02": "终止重大协议",
    "2.01": "完成收购或出售资产",
    "2.02": "公布财报业绩",
    "2.03": "新增重大债务",
    "2.05": "重组或裁员",
    "5.02": "高管或董事变动",
    "5.07": "股东大会投票结果",
    "7.01": "公开披露信息 (Reg FD)",
    "8.01": "其他事件",
    "9.01": "财务报表和附件",
}

_ticker_table = None  # 对照表很大（约 800KB），下载一次就存在这里，不用每次重下


def sec_get(url):
    if not SEC_USER_AGENT:
        raise RuntimeError("没有设置 SEC_USER_AGENT，SEC 会拒绝请求")
    resp = requests.get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=30)
    if resp.status_code == 404:
        raise RuntimeError("SEC 找不到这个资料，请确认 CIK 是否正确")
    if resp.status_code != 200:
        raise RuntimeError(f"SEC 返回 {resp.status_code}")
    return resp.json()


def load_ticker_table():
    global _ticker_table
    if _ticker_table is None:
        _ticker_table = list(sec_get(TICKERS_URL).values())
    return _ticker_table


def to_cik(cik_or_ticker):
    """接受 CIK（数字）或股票代码，统一变成补零到 10 位的 CIK。"""
    text = str(cik_or_ticker).strip()
    if text.isdigit():
        return text.zfill(10)
    for c in load_ticker_table():
        if c["ticker"].upper() == text.upper():
            return str(c["cik_str"]).zfill(10)
    raise ValueError(f"找不到股票代码 {text}，请先用 find_company 搜索")


# ========== 工具函数 ==========

def find_company(query, limit=5):
    query = query.strip()
    table = load_ticker_table()

    # 1. 股票代码完全相同，最准确
    exact = [c for c in table if c["ticker"].upper() == query.upper()]

    # 2. 公司名包含所有关键词，例如 "apple" 或 "berkshire hathaway"
    words = query.lower().split()
    by_name = [
        c for c in table
        if all(w in c["title"].lower() for w in words) and c not in exact
    ]

    matches = (exact + by_name)[:limit]
    return [
        {"ticker": c["ticker"], "name": c["title"], "cik": str(c["cik_str"]).zfill(10)}
        for c in matches
    ]


def get_company_filings(cik, form_types=None, limit=10):
    cik = to_cik(cik)
    forms = form_types or DEFAULT_FORMS
    data = sec_get(SUBMISSIONS_URL.format(cik=cik))

    # SEC 的格式是「一栏一栏」的：每种资料一个列表，用同样的位置对应
    recent = data["filings"]["recent"]
    filings = []
    for i, form in enumerate(recent["form"]):
        if form not in forms:
            continue  # 跳过 Form 4、424B2 这些杂讯

        filing = {
            "form": form,
            "filing_date": recent["filingDate"][i],
            "report_date": recent["reportDate"][i],
            "url": ARCHIVE_URL.format(
                cik=int(cik),
                accession=recent["accessionNumber"][i].replace("-", ""),
                document=recent["primaryDocument"][i],
            ),
        }
        if form.startswith("8-K") and recent["items"][i]:
            codes = recent["items"][i].split(",")
            filing["events"] = [f"{c} {EIGHT_K_ITEMS.get(c, '')}".strip() for c in codes]

        filings.append(filing)
        if len(filings) >= limit:
            break

    return {
        "company": data["name"],
        "cik": cik,
        "tickers": data.get("tickers", []),
        "fiscal_year_end": data.get("fiscalYearEnd"),  # 例如 "0926" 代表财年在 9 月底结束
        "filings": filings,
    }


# ========== 给代码用：名字 → 函数 ==========

TOOL_FUNCTIONS = {
    "find_company": find_company,
    "get_company_filings": get_company_filings,
}


# ========== 给模型看：说明书 ==========

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "find_company",
            "description": (
                "在 SEC 的美国上市公司名单里，用股票代码或英文公司名找出 CIK（SEC 的公司编号）。"
                "查公司文件或财报之前，如果不确定股票代码，先用这个工具确认。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "股票代码（例如 AAPL）或英文公司名（例如 apple、berkshire hathaway）",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回几个结果，默认 5",
                        "minimum": 1,
                        "maximum": 20,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_company_filings",
            "description": (
                "查美国上市公司最近向 SEC 提交的文件清单，返回文件类型、提交日期、报告期和原文连结。"
                "默认只返回 10-K（年报）、10-Q（季报）、8-K（重大事件）。"
                "8-K 会附上事件类型，例如 2.02 公布财报业绩、5.02 高管变动。"
                "这个工具只给文件清单，不包含财报数字。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cik": {
                        "type": "string",
                        "description": "公司的 CIK，或股票代码（例如 AAPL）",
                    },
                    "form_types": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": ["10-K", "10-Q", "8-K", "10-K/A", "10-Q/A", "8-K/A", "DEF 14A", "S-1", "4"],
                        },
                        "description": (
                            "要哪些文件类型，不填就是 10-K、10-Q、8-K。"
                            "/A 是修正版；DEF 14A 是股东大会委托书（含高管薪酬）；S-1 是上市申请；4 是内部人交易"
                        ),
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回几份文件，默认 10，最新的在前",
                        "minimum": 1,
                        "maximum": 40,
                    },
                },
                "required": ["cik"],
            },
        },
    },
]
