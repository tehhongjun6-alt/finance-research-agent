"""SEC EDGAR tools: official filings of US listed companies. Free, no key, but SEC_USER_AGENT must be set.
SEC EDGAR 工具：美国上市公司的官方文件。免费，不需要 key，但要设置 SEC_USER_AGENT。

Three tools: / 三个工具：
- find_company: ticker or company name -> CIK (SEC's company ID) / - find_company：股票代码或公司名 → CIK（SEC 给公司的编号）
- get_company_filings: list a company's recent filings by CIK (10-K, 10-Q, 8-K...) / - get_company_filings：用 CIK 查公司最近交了哪些文件（10-K、10-Q、8-K……）
- get_company_financials: financial statement figures (revenue, net income, EPS, total assets...) / - get_company_financials：查财报数字（营收、净利润、EPS、总资产……）
"""
from datetime import date, timedelta

import requests

from config import SEC_USER_AGENT

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
CONCEPT_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{tag}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SUBMISSIONS_FILE_URL = "https://data.sec.gov/submissions/{name}"  # Older filing history / 更旧的申报记录
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

DEFAULT_FORMS = ["10-K", "10-Q", "8-K"]

# 8-K item numbers are event types; translate the common ones so the model understands / 8-K 的 item 编号代表事件类型，翻译常见的几个，模型才看得懂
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

# ========== Common financial metrics / 常用财报科目清单 ==========
# The same metric uses different names (tags) across companies, even across years of one company. / 同一个科目，不同公司（甚至同一家公司不同年份）会用不同的名字（tag）。
# Each metric lists several common tags; the tool tries them all and picks the one with the newest data. / 每个科目列出几个常见的 tag，工具会全部试一遍，挑数据最新的那个。
# kind: flow = total over a period (revenue, profit); stock = balance on a date (assets, liabilities)
# kind：flow = 一段期间的累计（营收、利润）；stock = 某一天的余额（资产、负债）

METRICS = {
    "revenue": {
        "name": "营收",
        "tags": [
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet",
        ],
        "unit": "USD", "kind": "flow",
    },
    "gross_profit": {"name": "毛利", "tags": ["GrossProfit"], "unit": "USD", "kind": "flow"},
    "operating_income": {"name": "营业利润", "tags": ["OperatingIncomeLoss"], "unit": "USD", "kind": "flow"},
    "net_income": {"name": "净利润", "tags": ["NetIncomeLoss", "ProfitLoss"], "unit": "USD", "kind": "flow"},
    "eps_diluted": {"name": "稀释每股收益", "tags": ["EarningsPerShareDiluted"], "unit": "USD/shares", "kind": "flow"},
    "eps_basic": {"name": "基本每股收益", "tags": ["EarningsPerShareBasic"], "unit": "USD/shares", "kind": "flow"},
    "rnd_expense": {"name": "研发费用", "tags": ["ResearchAndDevelopmentExpense"], "unit": "USD", "kind": "flow"},
    "operating_cash_flow": {
        "name": "经营现金流",
        "tags": ["NetCashProvidedByUsedInOperatingActivities"],
        "unit": "USD", "kind": "flow",
    },
    "capex": {
        "name": "资本支出",
        "tags": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
        "unit": "USD", "kind": "flow",
    },
    "total_assets": {"name": "总资产", "tags": ["Assets"], "unit": "USD", "kind": "stock"},
    "total_liabilities": {"name": "总负债", "tags": ["Liabilities"], "unit": "USD", "kind": "stock"},
    "stockholders_equity": {
        "name": "股东权益",
        "tags": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
        "unit": "USD", "kind": "stock",
    },
    "cash": {
        "name": "现金及约当现金",
        "tags": ["CashAndCashEquivalentsAtCarryingValue"],
        "unit": "USD", "kind": "stock",
    },
}

_ticker_table = None  # The lookup table is large (about 800KB); download once and keep it here / 对照表很大（约 800KB），下载一次就存在这里，不用每次重下


class SecNotFound(RuntimeError):
    """SEC returned 404: the data really doesn't exist (e.g. the company never used a tag)."""  # SEC 回 404：资料真的不存在（例如公司没用过某个科目 tag）。


def sec_status_error(status):
    """Errors other than 404: make clear it's an SEC-side problem, not "no data"."""  # 404 以外的错误：说清楚是 SEC 那边的问题，不是"没有数据"。
    if status in (403, 429):
        return RuntimeError(f"SEC 暂时拒绝请求（{status}，通常是限速），请稍后再试；这不代表没有数据")
    return RuntimeError(f"SEC 返回 {status}，暂时查不到；这不代表没有数据")


def sec_get(url):
    if not SEC_USER_AGENT:
        raise RuntimeError("没有设置 SEC_USER_AGENT，SEC 会拒绝请求")
    resp = requests.get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=30)
    if resp.status_code == 404:
        raise SecNotFound("SEC 找不到这个资料，请确认 CIK 是否正确")
    if resp.status_code != 200:
        raise sec_status_error(resp.status_code)
    return resp.json()


def load_ticker_table():
    global _ticker_table
    if _ticker_table is None:
        _ticker_table = list(sec_get(TICKERS_URL).values())
    return _ticker_table


def to_cik(cik_or_ticker):
    """Accept a CIK (number) or ticker; return the CIK zero-padded to 10 digits."""  # 接受 CIK（数字）或股票代码，统一变成补零到 10 位的 CIK。
    text = str(cik_or_ticker).strip()
    if text.isdigit():
        return text.zfill(10)
    for c in load_ticker_table():
        if c["ticker"].upper() == text.upper():
            return str(c["cik_str"]).zfill(10)
    raise ValueError(f"找不到股票代码 {text}，请先用 find_company 搜索")


# ========== Tool functions / 工具函数 ==========

def find_company(query, limit=5):
    query = query.strip()
    table = load_ticker_table()

    # 1. Exact ticker match, most accurate / 1. 股票代码完全相同，最准确
    exact = [c for c in table if c["ticker"].upper() == query.upper()]

    # 2. Company name contains every keyword, e.g. "apple" or "berkshire hathaway" / 2. 公司名包含所有关键词，例如 "apple" 或 "berkshire hathaway"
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


def make_filing(block, i, cik):
    """Turn row i of SEC's column-wise format into one filing record."""  # 把 SEC「一栏一栏」格式里的第 i 笔，整理成一份文件的资料。
    form = block["form"][i]
    filing = {
        "form": form,
        "filing_date": block["filingDate"][i],
        "report_date": block["reportDate"][i],
        "url": ARCHIVE_URL.format(
            cik=int(cik),
            accession=block["accessionNumber"][i].replace("-", ""),
            document=block["primaryDocument"][i],
        ),
    }
    if form.startswith("8-K") and block["items"][i]:
        codes = block["items"][i].split(",")
        filing["events"] = [f"{c} {EIGHT_K_ITEMS.get(c, '')}".strip() for c in codes]
    return filing


def collect(block, cik, forms, start_date, end_date, limit, filings):
    """Pick matching filings from one block (newest to oldest) and add them to filings. / 从一个区块（由新到旧）挑出符合条件的文件，加进 filings。

    Returns why it stopped: / 返回为什么停下来：
    "limit": enough found, and at least one more match follows (so there really are more) / 已经够数，而且后面至少还有一份符合条件的（所以真的"还有更多"）
    "start": already older than start_date; the rest only gets older / 已经比 start_date 旧了，后面只会更旧
    None   : this block is done; older ones are in the next block / 这个区块看完了，更旧的要去下一个区块找
    """
    for i, form in enumerate(block["form"]):
        if form not in forms:
            continue  # Skip noise like Form 4 and 424B2 / 跳过 Form 4、424B2 这些杂讯
        filed = block["filingDate"][i]
        if end_date and filed > end_date:
            continue  # Newer than end_date; skip / 比结束日期新，跳过
        if start_date and filed < start_date:
            return "start"
        if len(filings) >= limit:
            return "limit"
        filings.append(make_filing(block, i, cik))
    return None


def get_company_filings(cik, form_types=None, limit=10, start_date=None, end_date=None):
    """start_date / end_date: only filings submitted in this period (by filing date, inclusive). / start_date / end_date：只要这段期间提交的文件（按提交日期，包含当天）。

    SEC splits filing history into blocks: recent holds about the last 1,000, older ones are in extra files
    SEC 把申报记录分成好几块：recent 是最近约 1,000 笔，更旧的放在额外的文件里
    (e.g. Apple's recent only goes back to October 2015). Older files are read only when recent isn't enough.
    （例如苹果的 recent 只到 2015 年 10 月）。recent 找不够时，才去翻旧文件。
    """
    cik = to_cik(cik)
    forms = form_types or DEFAULT_FORMS
    data = sec_get(SUBMISSIONS_URL.format(cik=cik))

    recent = data["filings"]["recent"]
    older_files = sorted(data["filings"].get("files", []), key=lambda f: f["filingTo"], reverse=True)

    filings = []
    stop = collect(recent, cik, forms, start_date, end_date, limit, filings)
    searched_back_to = recent["filingDate"][-1] if recent["filingDate"] else None

    # recent is done but not enough (stop is None): go through older files, newest to oldest / recent 看完了还不够（stop 是 None），就由新到旧翻旧文件
    for f in older_files:
        if stop is not None:
            break
        if end_date and f["filingFrom"] > end_date:
            continue  # The whole file is newer than end_date; no need to download / 整个文件都比结束日期新，不用下载
        block = sec_get(SUBMISSIONS_FILE_URL.format(name=f["name"]))
        stop = collect(block, cik, forms, start_date, end_date, limit, filings)
        searched_back_to = f["filingFrom"]

    # Tell the model how far the data goes, so it doesn't treat a partial result as complete / 告诉模型资料涵盖到哪里，免得把不完整的结果当成完整的
    all_dates = [d for d in [searched_back_to] + [f["filingFrom"] for f in older_files] if d]
    coverage = {
        "edgar_history_starts": min(all_dates) if all_dates else None,
        "more_available": stop == "limit",
    }
    if stop == "limit":
        coverage["note"] = (
            f"符合条件的文件超过 {limit} 份，只列出最新的 {limit} 份；"
            "要看更早的，请用 start_date / end_date 缩小期间再查"
        )
    elif start_date and coverage["edgar_history_starts"] and start_date < coverage["edgar_history_starts"]:
        coverage["note"] = (
            f"SEC 电子资料从 {coverage['edgar_history_starts']} 开始，更早的文件在 EDGAR 里查不到，"
            "不代表公司那几年没有提交"
        )

    return {
        "company": data["name"],
        "cik": cik,
        "tickers": data.get("tickers", []),
        "fiscal_year_end": data.get("fiscalYearEnd"),  # e.g. "0926" means the fiscal year ends in late September / 例如 "0926" 代表财年在 9 月底结束
        "filings": filings,
        "coverage": coverage,
    }


def days_between(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def fetch_tag(cik, tag, unit):
    """Fetch one tag. SEC returns 404 when the company never used the tag; treat that as no data. / 查一个 tag。公司没用过这个 tag 时 SEC 会返回 404，当作没有数据。

    Only 404 means no data; rate limits (403/429) or server errors must be raised, / 只有 404 才当作没有数据；限速（403/429）或服务器错误要往上丢，
    otherwise the agent turns "SEC errored for a moment" into "this company has no such figure". / 不然 agent 会把"SEC 一时出错"说成"这家公司没有这个数字"。
    """
    try:
        data = sec_get(CONCEPT_URL.format(cik=cik, tag=tag))
    except SecNotFound:
        return None, []
    facts = [
        f for f in data["units"].get(unit, [])
        if f["form"] in ("10-K", "10-Q", "10-K/A", "10-Q/A")  # Official reports only / 只要正式财报
    ]
    return data["entityName"], facts


def keep_latest_filing(facts, key):
    # 同一个期间会在好几份财报里重复出现（今年年报会附上去年的数字），只留最新提交的那份。
    """The same period repeats across filings (this year's 10-K includes last year's figures); keep the latest filed."""
    latest = {}
    for f in facts:
        k = key(f)
        if k not in latest or f["filed"] > latest[k]["filed"]:
            latest[k] = f
    return list(latest.values())


def display(value, unit):
    """Turn 478834000000 into "4788.34 亿美元" so the model doesn't misread the digits."""  # 把 478834000000 变成「4788.34 亿美元」，避免模型看错位数。
    if unit == "USD/shares":
        return f"{value:.2f} 美元/股"
    return f"{value / 1e8:,.2f} 亿美元"


def prepare_facts(facts, kind, period):
    """Raw data of one tag -> usable data: filter by period type first, then dedupe (keep the latest filed per period).
    一个 tag 的原始数据 → 可以用的数据：先按期间类型筛选，再去掉重复（同一期间留最新提交的）。

    Must run before merging tags: e.g. annual balance-sheet values must be on the 10-K date, / 要在合并不同 tag 之前做：例如资产负债的年度值只能取年报那一天，
    and deduping first could keep the same date repeated in a later 10-Q, which "annual only" then drops, losing that year.
    如果先去重复，可能留下后来季报里重复列出的同一天，接着又被"只要年报"筛掉，那一年就不见了。
    """
    if kind == "stock":
        if period == "annual":
            facts = [f for f in facts if f["form"].startswith("10-K")]
        return keep_latest_filing(facts, key=lambda f: f["end"])
    facts = [f for f in facts if "start" in f]
    return keep_latest_filing(facts, key=lambda f: (f["start"], f["end"]))


def get_company_financials(cik, metric, period="annual", limit=8):
    if metric not in METRICS:
        raise ValueError(f"不支持的科目 {metric}，可用：{', '.join(METRICS)}")
    m = METRICS[metric]
    cik = to_cik(cik)

    # 1. Fetch every candidate tag / 1. 所有候选 tag 都拿下来
    per_tag = []
    for tag in m["tags"]:
        name, tag_facts = fetch_tag(cik, tag, m["unit"])
        tag_facts = prepare_facts(tag_facts, m["kind"], period)
        if tag_facts:
            per_tag.append((tag, name, tag_facts))
    if not per_tag:
        raise RuntimeError(f"这家公司的财报里找不到「{m['name']}」，可能用了不常见的科目名称")

    # 2. Merge: a company may rename a tag midway (e.g. Apple revenue used SalesRevenueNet before 2018).
    # 2. 合并：公司可能中途换过名字（例如苹果营收 2018 年以前用 SalesRevenueNet）。
    # Tags with newer data win; when two tags cover the same period use the newer, other tags only fill gaps
    #    数据越新的 tag 越优先；同一个期间两个 tag 都有时用较新的，其他 tag 只补缺的期间
    per_tag.sort(key=lambda t: max(f["end"] for f in t[2]), reverse=True)
    company = per_tag[0][1]
    key = (lambda f: f["end"]) if m["kind"] == "stock" else (lambda f: (f["start"], f["end"]))
    merged = {}
    for tag, _, tag_facts in per_tag:
        for f in tag_facts:
            merged.setdefault(key(f), {**f, "tag": tag})
    facts = list(merged.values())
    tags_used = [t for t, _, _ in per_tag]

    # 3. Pick the wanted period type / 3. 按期间类型挑出要的
    rows = []
    if m["kind"] == "stock":
        for f in facts:
            rows.append({"date": f["end"], "value": f["val"], "display": display(f["val"], m["unit"]),
                         "xbrl_tag": f["tag"]})
        rows.sort(key=lambda r: r["date"], reverse=True)
    else:
        # Revenue, profit: totals over a period. Period length tells full year from single quarter / 营收、利润：一段期间的累计。用期间长度判断是全年还是单季
        annual = [f for f in facts if 350 <= days_between(f["start"], f["end"]) <= 380]

        if period == "annual":
            chosen = [(f, False) for f in annual]
        else:
            chosen = [(f, False) for f in facts if 80 <= days_between(f["start"], f["end"]) <= 100]
            # Q4 isn't reported on its own (the 10-K only has the full year); compute it as "full year - first three quarters"
            # 第四季没有单独公布（年报只报全年），用「全年 − 前三季累计」算出来
            # EPS can't be subtracted like this (share counts differ each quarter), so only amount metrics / EPS 不能这样减（每季的股数不同），所以只算金额类的科目
            if m["unit"] == "USD":
                have_ends = {f["end"] for f, _ in chosen}
                for a in annual:
                    if a["end"] in have_ends:
                        continue
                    nine_months = [
                        f for f in facts
                        if f["start"] == a["start"] and 260 <= days_between(f["start"], f["end"]) <= 290
                    ]
                    if nine_months:
                        ytd = nine_months[0]
                        # Q4 starts the day after the last day of the nine-month total / 第四季从「前三季累计的最后一天」的隔天开始
                        q4_start = (date.fromisoformat(ytd["end"]) + timedelta(days=1)).isoformat()
                        q4 = {"start": q4_start, "end": a["end"], "val": a["val"] - ytd["val"], "tag": a["tag"]}
                        chosen.append((q4, True))

        for f, derived in chosen:
            row = {
                "period_start": f["start"],
                "period_end": f["end"],
                "value": f["val"],
                "display": display(f["val"], m["unit"]),
                "xbrl_tag": f["tag"],
            }
            if derived:
                row["note"] = "第四季没有单独公布，由全年减前三季累计算出"
            rows.append(row)
        rows.sort(key=lambda r: r["period_end"], reverse=True)

    # List only tag names that really contributed figures (some tags' periods all duplicate newer ones, so unused)
    # 只列出真的有贡献数字的科目名称（有些 tag 的期间全部和较新的重复，等于没用到）
    tags_used = [t for t in tags_used if any(r["xbrl_tag"] == t for r in rows)]
    date_key = "date" if m["kind"] == "stock" else "period_end"
    result = {
        "company": company,
        "metric": m["name"],
        "xbrl_tags": tags_used,  # Tag names used; the first is the current one / 用到的科目名称，第一个是目前在用的
        "unit": m["unit"],
        "period": "年度" if period == "annual" else "单季",
        "values": rows[:limit],
        # Tell the model how far the data goes, so "only part listed" isn't read as "that's all there is" / 告诉模型资料涵盖到哪里，免得把"只列出一部分"当成"只有这些"
        "coverage": {
            "earliest_available": rows[-1][date_key] if rows else None,
            "total_periods": len(rows),
            "more_available": len(rows) > limit,
        },
    }
    if len(rows) > limit:
        result["coverage"]["note"] = (
            f"共有 {len(rows)} 期，只列出最新的 {limit} 期；最早可以查到 {rows[-1][date_key]}，"
            "需要更早的请把 limit 调大（最多 20）"
        )
    if len(tags_used) > 1:
        result["tags_note"] = "公司中途换过科目名称，不同期间的数字来自不同名称，已合并；每一期的 xbrl_tag 标明来源"
    if period == "quarterly" and m["kind"] == "flow" and m["unit"] != "USD":
        result["note"] = "第四季的每股收益没有单独公布，也不能用全年减前三季推算，所以单季数据会缺第四季"
    return result


# ========== For code: name -> function / 给代码用：名字 → 函数 ==========

TOOL_FUNCTIONS = {
    "find_company": find_company,
    "get_company_filings": get_company_filings,
    "get_company_financials": get_company_financials,
}


# ========== For the model: tool specs / 给模型看：说明书 ==========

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
                "查美国上市公司向 SEC 提交的文件清单，返回文件类型、提交日期、报告期和原文连结。"
                "可以查到 SEC 电子化以来（约 1990 年代中期起）的全部文件，查旧文件请填 start_date / end_date。"
                "注意 coverage：more_available 为 true 表示还有更多没列出；note 会说明资料的涵盖范围。"
                "默认只返回 10-K（年报）、10-Q（季报）、8-K（重大事件）。"
                "8-K 会附上事件类型，例如 2.02 公布财报业绩、5.02 高管变动。"
                "这个工具只给文件清单，不包含财报数字，也不包含文件的文字内容；"
                "要知道文件里写了什么（例如 5.02 是哪位高管变动），把连结交给 read_filing 读取。"
                "只查需要的范围：问某段时间（例如\"这个月\"）就用 start_date / end_date；"
                "只关心某类文件就填 form_types，不确定就不要填（默认 10-K、10-Q、8-K）；"
                "4（内部人交易）数量很多，只有用户问到内部人买卖时才加。没有特别需要时用默认的 10 份就够了。"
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
                        "maximum": 20,
                    },
                    "start_date": {
                        "type": "string",
                        "format": "date",
                        "description": "只要这天（含）之后提交的文件，YYYY-MM-DD",
                    },
                    "end_date": {
                        "type": "string",
                        "format": "date",
                        "description": "只要这天（含）之前提交的文件，YYYY-MM-DD",
                    },
                },
                "required": ["cik"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_company_financials",
            "description": (
                "查美国上市公司财报里的数字（来自 SEC 的 10-K 年报和 10-Q 季报），最新的在前。"
                "可选科目：" + "、".join(f"{k}={v['name']}" for k, v in METRICS.items()) + "。"
                "每个数值附有 display 字段（例如「4788.34 亿美元」），引用数字时用 display，不要自己换算位数。"
                "注意：公司的财年不一定是日历年，回答时要写出期间的起止日期。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cik": {
                        "type": "string",
                        "description": "公司的 CIK，或股票代码（例如 AAPL）",
                    },
                    "metric": {
                        "type": "string",
                        "enum": list(METRICS),
                        "description": "要查的科目",
                    },
                    "period": {
                        "type": "string",
                        "enum": ["annual", "quarterly"],
                        "description": "annual=年度（默认）；quarterly=单季。资产、负债这类余额科目，quarterly 代表每季末的余额",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回几期，默认 8",
                        "minimum": 1,
                        "maximum": 20,
                    },
                },
                "required": ["cik", "metric"],
            },
        },
    },
]
