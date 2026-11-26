"""FRED (Federal Reserve Economic Data) tools. Needs a free FRED_API_KEY. / FRED（美联储经济数据库）工具。需要免费的 FRED_API_KEY。

Two tools: / 两个工具：
- get_fred_series: fetch data. Common IDs are listed so the model uses them directly / - get_fred_series：查数据。常用 ID 写在清单里，模型直接用
- search_fred_series: search for an ID by keyword when it isn't in the list / - search_fred_series：清单里没有时，用关键词搜索 ID
"""
import requests

from config import FRED_API_KEY
from tools.downsample import downsample

FRED_BASE = "https://api.stlouisfed.org/fred"


# ========== Common series list (all confirmed to exist) / 常用 series 清单（都已确认存在） ==========
# (series_id, name, note). For "index" series, use units=pc1 for growth or inflation rates / (series_id, 名称, 说明)。"指数"类的数据，问增长率或通胀率时要用 units=pc1

COMMON_SERIES = [
    # Interest rates / 利率
    ("FEDFUNDS", "联邦基金有效利率", "月度，%"),
    ("DFF", "联邦基金有效利率", "日度，%"),
    ("DFEDTARU", "联邦基金目标区间上限", "日度，%"),
    ("DFEDTARL", "联邦基金目标区间下限", "日度，%"),
    ("SOFR", "担保隔夜融资利率", "日度，%"),
    ("DGS3MO", "3 个月国债收益率", "日度，%"),
    ("DGS2", "2 年期国债收益率", "日度，%"),
    ("DGS10", "10 年期国债收益率", "日度，%"),
    ("DGS30", "30 年期国债收益率", "日度，%"),
    ("T10Y2Y", "10 年减 2 年国债利差", "日度，%，负数代表倒挂"),
    ("T10Y3M", "10 年减 3 个月国债利差", "日度，%"),
    ("DFII10", "10 年期实际利率 (TIPS)", "日度，%"),
    ("MORTGAGE30US", "30 年固定房贷利率", "周度，%"),
    # Inflation / 通胀
    ("CPIAUCSL", "CPI", "月度，指数；通胀率用 pc1"),
    ("CPILFESL", "核心 CPI（不含食品能源）", "月度，指数；通胀率用 pc1"),
    ("PCEPI", "PCE 物价指数", "月度，指数；通胀率用 pc1"),
    ("PCEPILFE", "核心 PCE（美联储 2% 目标）", "月度，指数；通胀率用 pc1"),
    ("PPIACO", "生产者物价指数 PPI", "月度，指数；涨幅用 pc1"),
    ("T10YIE", "10 年期通胀预期", "日度，%"),
    # Employment / 就业
    ("UNRATE", "失业率", "月度，%"),
    ("PAYEMS", "非农就业人数", "月度，千人；每月新增用 chg"),
    ("ICSA", "初请失业金人数", "周度，人数"),
    ("CES0500000003", "平均时薪", "月度，美元；工资涨幅用 pc1"),
    ("JTSJOL", "职位空缺数", "月度，千个"),
    ("CIVPART", "劳动参与率", "月度，%"),
    # Economic growth / 经济增长
    ("GDPC1", "实际 GDP", "季度，十亿美元；年增长率用 pc1"),
    ("A191RL1Q225SBEA", "实际 GDP 季度年化增长率", "季度，%"),
    ("RSAFS", "零售销售", "月度，百万美元；增长用 pch 或 pc1"),
    ("INDPRO", "工业生产指数", "月度，指数；增长用 pc1"),
    ("UMCSENT", "密歇根大学消费者信心", "月度，指数"),
    ("HOUST", "新屋开工", "月度，千套"),
    # Money and liquidity / 货币与流动性
    ("M2SL", "M2 货币供应", "月度，十亿美元；增长用 pc1"),
    ("WALCL", "美联储资产负债表总额", "周度，百万美元"),
    ("RRPONTSYD", "隔夜逆回购余额", "日度，十亿美元"),
    # Risk and markets / 风险与市场
    ("VIXCLS", "VIX 恐慌指数", "日度，指数"),
    ("STLFSI4", "圣路易斯联储金融压力指数", "周度，指数，0 为正常"),
    ("BAMLH0A0HYM2", "高收益债利差", "日度，%；历史数据可能不完整"),
    ("SP500", "标普 500 指数", "日度，指数；只有近 10 年"),
    ("DTWEXBGS", "美元指数（广义）", "日度，指数"),
    ("DEXMAUS", "美元兑令吉汇率（1 美元 = 多少令吉）", "日度；只用于历史，最新一笔落后约一周，今天的汇率用 get_exchange_rate"),
    ("DCOILWTICO", "WTI 原油价格", "日度，美元/桶"),
]


def common_series_text():
    return "\n".join(f"{sid}: {name}（{note}）" for sid, name, note in COMMON_SERIES)


def fred_get(path, params):
    if not FRED_API_KEY:
        raise RuntimeError("没有设置 FRED_API_KEY，暂时无法查询 FRED 数据")
    params = {**params, "api_key": FRED_API_KEY, "file_type": "json"}
    try:
        resp = requests.get(f"{FRED_BASE}{path}", params=params, timeout=20)
    except requests.RequestException as e:
        # Network error messages include the full URL (with api_key); keep only the error type and cut the exception chain
        # 网络错误的信息会带完整网址（含 api_key），只留错误类型，并切断错误链
        raise RuntimeError(f"连不上 FRED（{type(e).__name__}），请检查网络后再试") from None
    # No raise_for_status(): its message includes the full URL and would leak api_key to the model
    # 不用 raise_for_status()：它的错误信息带完整 URL，会把 api_key 泄露给模型
    if resp.status_code != 200:
        raise RuntimeError(f"FRED 返回 {resp.status_code}: {resp.text[:300]}")
    return resp.json()


# ========== Tool functions / 工具函数 ==========

UNITS_MEANING = {
    "lin": "原始数值，单位见 original_units",
    "chg": "和上一期相比的变化量，单位同 original_units",
    "pch": "和上一期相比的百分比变化 (%)",
    "pc1": "和去年同期相比的百分比变化 (%)，即同比",
}


def get_fred_series(series_id, limit=12, units="lin", start_date=None, end_date=None):
    params = {"series_id": series_id.upper(), "units": units}

    if start_date or end_date:
        # Date range given: fetch the whole range, oldest to newest / 指定了日期范围：从旧到新，拿整段
        params["sort_order"] = "asc"
        if start_date:
            params["observation_start"] = start_date
        if end_date:
            params["observation_end"] = end_date
    else:
        # No dates: fetch the latest limit rows / 没指定日期：拿最新的 limit 笔
        # Fetch 10 extra: the latest periods may be "." (no data), so there are still enough after filtering / 多拿 10 笔备用：最新几期可能是 "."（没数据），过滤后才不会不够
        params["sort_order"] = "desc"
        params["limit"] = limit + 10

    # 1st FRED call: what this ID is called and its unit (for labelling) / 第 1 次问 FRED：这个 ID 叫什么、单位是什么（贴标签用）
    info = fred_get("/series", {"series_id": series_id.upper()})["seriess"][0]

    # 2nd FRED call: the numbers / 第 2 次问 FRED：数字是多少
    observations = fred_get("/series/observations", params)["observations"]
    result = [
        {"date": o["date"], "value": float(o["value"])}
        for o in observations
        if o["value"] != "."  # "." means no data; drop it / "." 代表没有数据，丢掉
    ]
    extra = {}
    if not (start_date or end_date):
        result = result[:limit]
    elif result:
        # A date range can be long (e.g. ten years of daily data is about 2,500 rows): / 日期范围可能很长（例如十年的每日数据约 2,500 笔）：
        # compute summary on the full data first, then downsample, so the high and low aren't lost to downsampling
        # 先用完整数据算好 summary，再降频，最高最低才不会因为降频而漏掉
        highest = max(result, key=lambda o: o["value"])
        lowest = min(result, key=lambda o: o["value"])
        extra["summary"] = {
            "start": result[0],
            "end": result[-1],
            "high": highest,
            "low": lowest,
            "count": len(result),
        }
        sampled, frequency = downsample(result)
        if frequency:
            extra["note"] = (
                f"期间共 {len(result)} 笔，observations 已降频为{frequency}一笔（取每期最后一个值）；"
                "期间最高最低和起讫值以 summary 为准"
            )
            result = sampled

    return {
        "series_id": info["id"],
        "title": info["title"],
        "frequency": info["frequency"],
        "seasonal_adjustment": info["seasonal_adjustment"],
        "original_units": info["units"],
        # With transforms like pc1 the numbers mean something else; say so, or the model sees "Index" but gets 3.7
        # 用了 pc1 等转换时，数字的意思就变了，要讲清楚，免得模型看到 "Index" 却拿到 3.7
        "values_are": UNITS_MEANING[units],
        "observations": result,
        **extra,
    }


def search_fred_series(keyword, limit=5):
    data = fred_get("/series/search", {
        "search_text": keyword,
        "limit": limit,
        "order_by": "popularity",  # Most popular first; usually the most authoritative one / 最多人用的排前面，通常就是最权威的那个
        "sort_order": "desc",
    })
    return [
        {
            "id": s["id"],
            "title": s["title"],
            "frequency": s["frequency_short"],
            "units": s["units_short"],
            "seasonal_adjustment": s["seasonal_adjustment_short"],
            "last_date": s["observation_end"],
        }
        for s in data["seriess"]
    ]


# ========== For code: name -> function / 给代码用：名字 → 函数 ==========

TOOL_FUNCTIONS = {
    "get_fred_series": get_fred_series,
    "search_fred_series": search_fred_series,
}


# ========== For the model: tool specs / 给模型看：说明书 ==========

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_fred_series",
            "description": (
                "查询美国联邦储备经济数据库 (FRED) 的时间序列数据。\n"
                "先从下面的常用清单找 series_id；清单里没有，才用 search_fred_series 搜索，不要凭记忆猜 ID。\n"
                "标明「指数」的数据，原始值不是百分比；问增长率或通胀率时要用 units=pc1。\n"
                "FRED 没有金价、银价和个股股价；这些用 get_stock_price（黄金 XAU/USD）。\n\n"
                "常用清单：\n" + common_series_text()
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "series_id": {"type": "string", "description": "FRED 序列代码，例如 DGS10"},
                    "units": {
                        "type": "string",
                        "enum": ["lin", "chg", "pch", "pc1"],
                        "description": (
                            "数据转换：lin=原始数值（默认）；chg=和上一期的差；"
                            "pch=和上一期比的百分比变化；pc1=和去年同期比的百分比变化（同比，例如通胀率）"
                        ),
                    },
                    "start_date": {
                        "type": "string",
                        "format": "date",
                        "description": "开始日期 YYYY-MM-DD。要查某段历史时才填，填了就忽略 limit；超过 150 笔会自动降频并附 summary",
                    },
                    "end_date": {
                        "type": "string",
                        "format": "date",
                        "description": "结束日期 YYYY-MM-DD。要查某段历史时才填",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "没填日期时，返回最近多少期，默认 12，最新的在前",
                        "minimum": 1,
                        "maximum": 100,
                    },
                },
                "required": ["series_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_fred_series",
            "description": (
                "用英文关键词搜索 FRED，找出 series_id。只有在 get_fred_series 的常用清单里找不到时才用。"
                "结果按使用人数排序，通常第一个最权威；留意 frequency（频率）和 seasonal_adjustment（是否季节调整）。"
                "注意：FRED 没有金价、银价和个股股价，不要在这里搜；黄金用 get_stock_price 的 XAU/USD，白银用 XAG/USD。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "英文关键词，例如 'home price index'、'auto sales'",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "返回几个结果，默认 5",
                        "minimum": 1,
                        "maximum": 10,
                    },
                },
                "required": ["keyword"],
            },
        },
    },
]