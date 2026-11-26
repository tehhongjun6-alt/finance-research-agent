"""个股股价工具：用 Alpha Vantage 查美股每日股价。

免费 key 在 https://www.alphavantage.co/support/#api-key 申请，写进 .env 的 ALPHA_VANTAGE_API_KEY。
免费额度很小（大约每天 25 次），所以一个问题尽量只查一次。

用的是 TIME_SERIES_DAILY（免费版），compact 模式只回传最近约 100 个交易日。
注意：这是"未复权"价格，期间如果有拆股，价格会突然跳动。
"""
import requests

from config import ALPHA_VANTAGE_API_KEY

AV_URL = "https://www.alphavantage.co/query"


def av_get(params):
    if not ALPHA_VANTAGE_API_KEY:
        raise RuntimeError("没有设置 ALPHA_VANTAGE_API_KEY，查不了个股股价")
    params = {**params, "apikey": ALPHA_VANTAGE_API_KEY}
    resp = requests.get(AV_URL, params=params, timeout=30)
    # 不用 raise_for_status：它的错误信息会带出完整网址，等于把 key 印出来
    if resp.status_code != 200:
        raise RuntimeError(f"Alpha Vantage 返回 {resp.status_code}")
    data = resp.json()

    # Alpha Vantage 出错时也是 200，错误写在 JSON 里
    if "Error Message" in data:
        raise RuntimeError("查不到这个股票代码，请确认 ticker 是否正确（例如 NVDA、AAPL）")
    if "Note" in data or "Information" in data:
        # 通常是超过免费额度，或这个功能要付费
        raise RuntimeError(f"Alpha Vantage 拒绝了请求：{data.get('Note') or data.get('Information')}")
    return data


def get_stock_price(ticker, start_date=None, end_date=None, limit=20):
    """查一只美股的每日股价。

    不给日期：回传最近 limit 个交易日
    给日期：回传这段期间的每一天（只能查最近约 100 个交易日）
    """
    ticker = ticker.strip().upper()
    data = av_get({"function": "TIME_SERIES_DAILY", "symbol": ticker})
    series = data.get("Time Series (Daily)", {})
    if not series:
        raise RuntimeError(f"{ticker} 没有股价资料")

    # 转成由旧到新的清单
    prices = []
    for day in sorted(series):
        row = series[day]
        prices.append({
            "date": day,
            "open": float(row["1. open"]),
            "high": float(row["2. high"]),
            "low": float(row["3. low"]),
            "close": float(row["4. close"]),
            "volume": int(row["5. volume"]),
        })

    earliest = prices[0]["date"]
    notes = ["价格为未复权收盘价（美元）；期间如有拆股，价格会出现跳动"]

    if start_date or end_date:
        if start_date and start_date < earliest:
            notes.append(f"免费资料只到 {earliest}，更早的日期查不到")
        prices = [
            p for p in prices
            if (not start_date or p["date"] >= start_date) and (not end_date or p["date"] <= end_date)
        ]
    else:
        prices = prices[-limit:]

    if not prices:
        raise RuntimeError(f"{ticker} 在 {start_date} 到 {end_date} 之间没有交易日资料")

    first, last = prices[0], prices[-1]
    highest = max(prices, key=lambda p: p["high"])
    lowest = min(prices, key=lambda p: p["low"])

    return {
        "ticker": ticker,
        "last_refreshed": data["Meta Data"].get("3. Last Refreshed"),
        "source": "Alpha Vantage",
        # 程序先算好，模型不用自己算，比较不会算错
        "summary": {
            "start_date": first["date"],
            "start_close": first["close"],
            "end_date": last["date"],
            "end_close": last["close"],
            "change_pct": round((last["close"] / first["close"] - 1) * 100, 2),
            "period_high": highest["high"],
            "period_high_date": highest["date"],
            "period_low": lowest["low"],
            "period_low_date": lowest["date"],
            "trading_days": len(prices),
        },
        "prices": prices,
        "notes": notes,
    }


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_stock_price",
            "description": (
                "查一只美股的每日股价（开盘、最高、最低、收盘、成交量），来源 Alpha Vantage。"
                "会附上期间涨跌幅、最高价、最低价，直接引用 summary，不要自己重算。"
                "只能查最近约 100 个交易日；价格未复权。"
                "免费额度很小，一个问题里同一只股票只查一次，用 start_date / end_date 一次查完整段期间。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "美股代码，例如 NVDA、AAPL"},
                    "start_date": {"type": "string", "format": "date", "description": "开始日期 YYYY-MM-DD"},
                    "end_date": {"type": "string", "format": "date", "description": "结束日期 YYYY-MM-DD"},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 100,
                        "description": "不给日期时，回传最近几个交易日，默认 20",
                    },
                },
                "required": ["ticker"],
            },
        },
    }
]

TOOL_FUNCTIONS = {"get_stock_price": get_stock_price}
